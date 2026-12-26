"""Investigation service: creates a run, executes the workflow, persists the result.

`run_workflow` is pure orchestration (no database writes except through the injected sink), so the
unit tests run the same code path as the service. `execute_run` adds the database cancel flag and
persistence. The control plane can cancel a run while it executes: the shared state asks the
database before every write, so a cancelled run cannot write evidence after the cancel is recorded.
"""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from psycopg.types.json import Jsonb

from app.agents.planner_agent import build_single_task
from app.agents.supervisor_agent import PERIL_LABEL
from app.baselines.deterministic import RULE_NOTE, verdict_for
from app.models import (
    Conflict,
    Finding,
    InvestigationRequest,
    InvestigationResult,
    RunMetrics,
    RunStatus,
    TaskStatus,
)
from app.orchestration.context import RunContext
from app.orchestration.state import PgSink, SharedState

STOP_TO_STATUS = {
    "cancelled": RunStatus.cancelled,
    "budget_exhausted": RunStatus.budget_exhausted,
    "deadline_exceeded": RunStatus.deadline_exceeded,
    "dependency_failed": RunStatus.failed,
}


def question_hash(question: str) -> str:
    return hashlib.sha256(question.encode("utf-8")).hexdigest()


def load_claim(pool, claim_id: str) -> dict[str, Any] | None:
    with pool.connection() as conn:
        row = conn.execute("SELECT * FROM claims.claims WHERE claim_id = %s", (claim_id,)).fetchone()
    if row is None:
        return None
    row["loss_date"] = row["loss_date"].isoformat()
    row["reported_date"] = row["reported_date"].isoformat()
    row["amount_claimed"] = float(row["amount_claimed"])
    return row


def is_cancel_requested(pool, run_id: str) -> bool:
    with pool.connection() as conn:
        row = conn.execute("SELECT cancel_requested FROM runs.investigation_runs WHERE run_id = %s", (run_id,)).fetchone()
    return bool(row and row["cancel_requested"])


def create_run(pool, *, claim: dict, request: InvestigationRequest, requested_by: str) -> str:
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    config = request.model_dump(exclude={"question"})
    with pool.connection() as conn:
        conn.execute(
            """INSERT INTO runs.investigation_runs (run_id, claim_id, requested_by, mode, question_sha256, status, config)
               VALUES (%s, %s, %s, %s, %s, 'running', %s)""",
            (run_id, claim["claim_id"], requested_by, request.mode, question_hash(request.question), Jsonb(config)),
        )
    return run_id


def run_workflow(
    *, graph, index, claim: dict, request: InvestigationRequest, run_id: str, sink, is_cancelled: Callable[[], bool],
    allow_fault_injection: bool, quarantined_chunks: int, clock: Callable[[], float] = time.time,
) -> InvestigationResult:
    started = clock()
    if request.mode == "deterministic":
        verdict, statement = verdict_for(claim)
        return InvestigationResult(
            run_id=run_id, claim_id=claim["claim_id"], mode="deterministic", status=RunStatus.completed,
            stop_reason=None, verdict=verdict, summary=f"{statement} {RULE_NOTE}", findings=[], conflicts=[],
            unresolved=["no evidence was retrieved, so no finding is cited"], evidence=[], tasks=[],
            metrics=RunMetrics(duration_ms=int((clock() - started) * 1000)), review_status="pending",
        )

    state = SharedState(run_id, guard=is_cancelled, sink=sink, clock=clock)
    run = RunContext(
        run_id=run_id, claim=claim, state=state, index=index, clock=clock, is_cancelled=is_cancelled,
        run_deadline=started + request.deadline_seconds, run_budget=request.budget_cost,
        fault_plan=dict(request.inject_transient_faults) if allow_fault_injection else {},
        latency_ms=request.simulate_latency_ms if allow_fault_injection else 0,
        ablate=set(request.ablate), max_cost_per_task=request.max_cost_per_task,
        quarantined_chunks=quarantined_chunks,
    )
    initial: dict[str, Any] = {"run": run, "mode": request.mode, "tasks": {}, "results": [], "stop": None}
    if request.mode == "single_agent":
        initial["tasks"] = {"single_agent": build_single_task(
            run_id=run_id, claim=claim, run_deadline=run.run_deadline, max_cost=request.max_cost_per_task, now=clock())}
    final = graph.invoke(initial)
    return _summarise(run, final, request, started, clock)


def _summarise(run: RunContext, final: dict, request: InvestigationRequest, started: float, clock) -> InvestigationResult:
    state = run.state
    stop = final.get("stop")
    status = STOP_TO_STATUS.get(stop, RunStatus.completed) if stop else RunStatus.completed

    findings = [Finding.model_validate(f) for f in state.of_kind("finding")]
    overall = next((f for f in findings if f.finding_id == "F-overall"), None)
    verdict = overall.verdict if (overall and status == RunStatus.completed) else "insufficient_evidence"
    unresolved = [lim["text"] for lim in state.of_kind("limitation")]
    summary = overall.statement if overall else "No verdict could be published."
    if status != RunStatus.completed:
        summary = f"Investigation stopped ({stop}). No verdict is published. {summary}"
    summary += " Final decision rests with a claims professional."

    tasks = list(final.get("results", []))
    metrics = RunMetrics(
        duration_ms=int((clock() - started) * 1000), total_cost=round(run.run_cost, 6), tool_calls=run.tool_calls,
        tasks_succeeded=sum(1 for r in tasks if r.status == TaskStatus.succeeded),
        tasks_failed=sum(1 for r in tasks if r.status in (TaskStatus.failed, TaskStatus.timeout,
                                                           TaskStatus.budget_exhausted, TaskStatus.cancelled)),
        tasks_skipped=sum(1 for r in tasks if r.status == TaskStatus.skipped),
        evidence_count=len(state.evidence()), duplicates_merged=run.duplicates_merged,
        rejected_evidence=run.rejected_evidence, quarantined_chunks=run.quarantined_chunks, retries=run.retries,
    )
    return InvestigationResult(
        run_id=run.run_id, claim_id=run.claim_id, mode=request.mode, status=status, stop_reason=stop,
        verdict=verdict, summary=summary, findings=findings,
        conflicts=[Conflict.model_validate(c) for c in state.of_kind("conflict")],
        unresolved=unresolved, evidence=state.evidence(), tasks=tasks, metrics=metrics, review_status="pending",
    )


def execute_run(deps, run_id: str, claim: dict, request: InvestigationRequest, requested_by: str) -> InvestigationResult:
    pool = deps.pool
    result = run_workflow(
        graph=deps.graph, index=deps.index, claim=claim, request=request, run_id=run_id,
        sink=PgSink(pool), is_cancelled=lambda: is_cancel_requested(pool, run_id),
        allow_fault_injection=deps.settings.allow_fault_injection,
        quarantined_chunks=deps.index.count_quarantined(claim["claim_id"], claim["policy_id"]),
    )
    if deps.answerer is not None and result.findings:
        result.summary = deps.answerer.phrase(result.summary, [f.statement for f in result.findings])
    persist(pool, result, requested_by)
    return result


def persist(pool, result: InvestigationResult, requested_by: str) -> None:
    with pool.connection() as conn:
        conn.execute(
            """UPDATE runs.investigation_runs SET status = %s, stop_reason = %s, total_cost = %s,
                 duration_ms = %s, finished_at = now(), result = %s WHERE run_id = %s""",
            (result.status.value, result.stop_reason, result.metrics.total_cost, result.metrics.duration_ms,
             Jsonb(result.model_dump(mode="json")), result.run_id),
        )
        conn.execute(
            """INSERT INTO runs.reviews (run_id, claim_id, status) VALUES (%s, %s, 'pending')
               ON CONFLICT (run_id) DO NOTHING""",
            (result.run_id, result.claim_id),
        )
        conn.execute(
            """INSERT INTO audit.events (request_id, run_id, subject_id, service_identity, resource, action, decision,
                 reason_code, detail) VALUES (%s, %s, %s, 'data-plane', 'investigation', 'complete', %s, %s, %s)""",
            (f"req-{uuid.uuid4().hex[:10]}", result.run_id, requested_by, result.verdict, result.stop_reason,
             Jsonb({"status": result.status.value, "evidence": result.metrics.evidence_count,
                    "mode": result.mode})),
        )


def run_in_background(deps, run_id: str, claim: dict, request: InvestigationRequest, requested_by: str) -> None:
    def target() -> None:
        try:
            execute_run(deps, run_id, claim, request, requested_by)
        except Exception as exc:  # noqa: BLE001 - recorded as a failed run; only the error class is stored
            with deps.pool.connection() as conn:
                conn.execute(
                    "UPDATE runs.investigation_runs SET status = 'failed', stop_reason = %s, finished_at = now() WHERE run_id = %s",
                    (f"internal_{type(exc).__name__}", run_id),
                )

    threading.Thread(target=target, name=f"run-{run_id}", daemon=True).start()


def label_for(peril: str) -> str:
    return PERIL_LABEL.get(peril, peril)
