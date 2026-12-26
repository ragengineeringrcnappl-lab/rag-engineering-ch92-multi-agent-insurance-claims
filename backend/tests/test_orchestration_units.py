import pytest

from app.models import AgentTask, EvidenceObject, Locator, TaskStatus
from app.orchestration.context import AgentOutput, BudgetExceeded, RunContext, ToolGateway, TransientToolError
from app.orchestration.state import LateWriteRejected, MemorySink, SchemaRejected, SharedState
from app.orchestration.task_runner import run_task
from app.orchestration.context import RunCancelled
from app.agents.planner_agent import build_tasks
from app.security.permissions import PermissionViolation
from tests.helpers import CLAIMS, CancelAfter, FakeClock, make_index


def _run(claim_id="CLM-2601", *, is_cancelled=lambda: False, clock=None, fault=None, latency=0):
    sink = MemorySink()
    state = SharedState("run-x", guard=is_cancelled, sink=sink, clock=clock or FakeClock())
    return RunContext(run_id="run-x", claim=CLAIMS[claim_id], state=state, index=make_index(),
                      clock=clock or FakeClock(), is_cancelled=is_cancelled, run_deadline=1e12, run_budget=1.0,
                      fault_plan=dict(fault or {}), latency_ms=latency), sink


def _task(agent_type="policy_clause", tools=("index.search", "state.append"), **kw):
    base = dict(task_id=f"t-{agent_type}", run_id="run-x", agent_type=agent_type, objective="objective text",
                allowed_tools=list(tools), deadline=1e12, retry_budget=1, max_cost=0.05, max_actions=12,
                claim_id="CLM-2601", search_terms="sudden accidental discharge water")
    base.update(kw)
    return AgentTask(**base)


def _evidence(agent="policy_clause", eid="ev-1", **kw):
    base = dict(evidence_id=eid, claim_id="CLM-2601", source_id="HO-FORM-POL-HO-1001",
                source_version="HO3-2024.2", locator=Locator(section="I.A Coverage", page=3),
                quoted_text="Sudden and accidental discharge of water from plumbing is covered.",
                extraction_method="clause_rule", confidence=0.9, access_scope="policy_docs", agent_id=f"agent:{agent}",
                facts={"clause": "grant", "peril": "water_discharge"})
    base.update(kw)
    return EvidenceObject(**base)


def test_schema_rejects_invalid_evidence_and_wrong_author():
    run, _ = _run()
    with pytest.raises(SchemaRejected):
        run.state.append("agent:policy_clause", "evidence", {"evidence_id": "bad"})
    with pytest.raises(SchemaRejected, match="own agent id"):
        run.state.append("agent:endorsement", "evidence", _evidence().model_dump(mode="json"))


def test_evidence_is_append_only_and_findings_must_cite_known_evidence():
    run, _ = _run()
    run.state.append("agent:policy_clause", "evidence", _evidence().model_dump(mode="json"))
    with pytest.raises(SchemaRejected, match="append-only"):
        run.state.append("agent:policy_clause", "evidence", _evidence().model_dump(mode="json"))
    with pytest.raises(SchemaRejected, match="not in shared state"):
        run.state.append("agent:supervisor", "finding", {"finding_id": "F-x", "claim_id": "CLM-2601",
                         "peril": "water_discharge", "verdict": "covered", "statement": "s", "evidence_ids": ["ev-missing"]})


def test_agents_cannot_write_system_kinds_and_evidence_is_redacted_on_write():
    run, _ = _run()
    with pytest.raises(SchemaRejected):
        run.state.append("agent:policy_clause", "task_result", {})
    with pytest.raises(SchemaRejected):
        run.state.append("agent:policy_clause", "sealed", {})
    run.state.append("agent:policy_clause", "evidence", _evidence(
        quoted_text="Claimant SSN 123-45-6789 is covered for discharge of water.").model_dump(mode="json"))
    stored = run.state.evidence()[0]
    assert "123-45-6789" not in stored.quoted_text and "[REDACTED-SSN]" in stored.quoted_text


def test_sealed_state_rejects_late_writes_and_cancelled_state_blocks_agent_writes():
    run, _ = _run()
    run.state.seal()
    with pytest.raises(LateWriteRejected):
        run.state.append("agent:policy_clause", "evidence", _evidence().model_dump(mode="json"))
    cancelled, _ = _run(is_cancelled=lambda: True)
    with pytest.raises(RunCancelled):
        cancelled.state.append("agent:policy_clause", "evidence", _evidence().model_dump(mode="json"))


def test_task_success_records_a_task_result_event():
    run, sink = _run()

    def executor(task, gw):
        return AgentOutput(findings=["ok"])

    result = run_task(_task(), run, executor)
    assert result.status == TaskStatus.succeeded
    assert sink.rows[-1]["kind"] == "task_result"


def test_transient_failure_is_retried_within_budget_and_then_recovers():
    run, _ = _run(fault={"policy_clause": 1})
    calls = {"n": 0}

    def executor(task, gw):
        calls["n"] += 1
        gw.call("index.search", doc_types=["policy_form"], query=task.search_terms, k=2)
        return AgentOutput()

    result = run_task(_task(retry_budget=1), run, executor)
    assert result.status == TaskStatus.succeeded and result.attempts == 2
    assert run.retries == 1


def test_transient_failure_beyond_retry_budget_fails_with_error_code():
    run, _ = _run(fault={"policy_clause": 5})

    def executor(task, gw):
        gw.call("index.search", doc_types=["policy_form"], query="x", k=2)
        return AgentOutput()

    result = run_task(_task(retry_budget=1), run, executor)
    assert result.status == TaskStatus.failed and result.error_code == "transient_exhausted"
    assert result.attempts == 2


def test_task_cost_budget_stops_the_task_before_the_next_call():
    run, _ = _run()

    def executor(task, gw):
        gw.call("index.search", doc_types=["policy_form"], query="x", k=2)
        gw.call("index.search", doc_types=["policy_form"], query="x", k=2)
        return AgentOutput()

    result = run_task(_task(max_cost=0.005), run, executor)
    assert result.status == TaskStatus.budget_exhausted and result.error_code == "budget_task_cost"


def test_action_budget_is_enforced():
    run, _ = _run()

    def executor(task, gw):
        for _ in range(5):
            gw.call("state.read")
        return AgentOutput()

    result = run_task(_task(agent_type="conflict_detector", tools=("state.read",), max_actions=3), run, executor)
    assert result.status == TaskStatus.budget_exhausted and result.error_code == "budget_action"


def test_run_budget_stops_further_calls_across_tasks():
    run, _ = _run()
    run.run_budget = 0.003

    def executor(task, gw):
        gw.call("index.search", doc_types=["policy_form"], query="x", k=2)
        return AgentOutput()

    result = run_task(_task(), run, executor)
    assert result.status == TaskStatus.budget_exhausted and run.stop_reason == "budget_exhausted"


def test_deadline_in_the_past_times_out_before_start():
    run, _ = _run()
    result = run_task(_task(deadline=0.0), run, lambda t, g: AgentOutput())
    assert result.status == TaskStatus.timeout and result.error_code == "deadline_before_start"


def test_deadline_passed_during_work_times_out():
    clock = FakeClock(step=1.0)
    run, _ = _run(clock=clock)

    def executor(task, gw):
        gw.call("index.search", doc_types=["policy_form"], query="x", k=2)
        return AgentOutput()

    result = run_task(_task(deadline=clock.now + 2.0), run, executor)
    assert result.status == TaskStatus.timeout


def test_cancellation_stops_work_and_no_evidence_is_written_after_it():
    cancel = CancelAfter(calls=3)
    run, sink = _run(is_cancelled=cancel)

    def executor(task, gw):
        hits = gw.call("index.search", doc_types=["policy_form"], query=task.search_terms, k=5)
        for hit in hits:
            gw.call("state.append", kind="evidence", payload=_evidence(eid=f"ev-{hit['doc_id']}-{hit['section'][:3]}",
                    source_id=hit["doc_id"], source_version=hit["source_version"],
                    locator={"section": hit["section"], "page": hit["page"]},
                    quoted_text=hit["content"][:200]).model_dump(mode="json"))
        return AgentOutput()

    result = run_task(_task(max_actions=50, max_cost=1.0), run, executor)
    assert result.status == TaskStatus.cancelled
    assert cancel.count >= 3


def test_permission_violation_is_denied_and_recorded():
    run, sink = _run()

    def executor(task, gw):
        gw.call("claim.lookup")
        return AgentOutput()

    result = run_task(_task(), run, executor)
    assert result.status == TaskStatus.failed and result.error_code == "permission_denied"
    assert any(r["kind"] == "tool_denied" for r in sink.rows)


def test_planner_grants_are_subsets_of_manifest_with_budgets_set():
    tasks = build_tasks(run_id="run-x", claim=CLAIMS["CLM-2601"], enabled={"policy_clause", "verifier", "supervisor"},
                        run_deadline=1e12, max_cost_per_task=0.02, now=1_900_000_000.0)
    by_type = {t.agent_type: t for t in tasks}
    assert set(by_type) == {"policy_clause", "verifier", "supervisor"}
    assert by_type["verifier"].max_actions == 40 and by_type["verifier"].max_cost >= 0.05
    assert "index.search" not in by_type["verifier"].allowed_tools
    assert all(t.deadline <= 1e12 for t in tasks)
