"""LangGraph workflow for one investigation:

    plan -> policy_clause -> endorsement -> document_examiner -> chronology
         -> verifier -> conflict_detector -> supervisor -> finalize

Single-agent baseline: single_agent -> finalize. Deterministic baseline runs outside the graph.

Edges are conditional. A critical task that ends in failure, timeout, budget exhaustion or
cancellation stops the graph and jumps to finalize, which seals the shared state and records the
stop reason. Non-critical specialists (endorsement, chronology, document_examiner) can fail and
leave a limitation in the brief. Ablated components are skipped and recorded as skipped.
"""

from __future__ import annotations

import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents import (
    chronology_agent,
    conflict_detector_agent,
    document_examiner_agent,
    endorsement_agent,
    planner_agent,
    policy_clause_agent,
    supervisor_agent,
    verifier_agent,
)
from app.baselines import single_agent
from app.models import AgentResult, AgentTask, TaskStatus
from app.orchestration.context import AgentOutput, RunContext
from app.orchestration.task_runner import run_task

SPECIALISTS = [
    ("policy_clause", policy_clause_agent.execute, True, None),
    ("endorsement", endorsement_agent.execute, False, "endorsement"),
    ("document_examiner", document_examiner_agent.execute, False, "document_examiner"),
    ("chronology", chronology_agent.execute, False, "chronology"),
    ("verifier", verifier_agent.execute, True, "verifier"),
    ("conflict_detector", conflict_detector_agent.execute, False, None),
    ("supervisor", supervisor_agent.execute, True, None),
]
STOP_BY_STATUS = {
    TaskStatus.cancelled: "cancelled",
    TaskStatus.timeout: "deadline_exceeded",
    TaskStatus.budget_exhausted: "budget_exhausted",
    TaskStatus.failed: "dependency_failed",
}


class GraphState(TypedDict, total=False):
    run: RunContext
    mode: str
    tasks: dict[str, AgentTask]
    results: list[AgentResult]
    stop: str | None
    started: float


def _skip_result(run: RunContext, task_type: str, reason: str) -> AgentResult:
    result = AgentResult(
        task_id=f"skipped-{task_type}", run_id=run.run_id, agent_id=f"agent:{task_type}", agent_type=task_type,
        status=TaskStatus.skipped, error_code=reason, attempts=0,
    )
    run.state.record_system("task_result", result.model_dump(mode="json"))
    return result


def _plan_node(state: GraphState) -> dict:
    run = state["run"]
    holder: dict[str, Any] = {}

    def executor(task: AgentTask, gateway) -> AgentOutput:
        claim = gateway.call("claim.lookup")
        enabled = {name for name, _, _, toggle in SPECIALISTS if toggle not in run.ablate}
        holder["tasks"] = {t.agent_type: t for t in planner_agent.build_tasks(
            run_id=run.run_id, claim=claim, enabled=enabled, run_deadline=run.run_deadline,
            max_cost_per_task=run.max_cost_per_task, now=run.clock(),
        )}
        return AgentOutput(findings=[f"planned {len(holder['tasks'])} tasks"])

    planner_task = AgentTask(
        task_id="task-planner", run_id=run.run_id, agent_type="planner", objective="Plan the investigation.",
        allowed_tools=["claim.lookup"], deadline=run.run_deadline, retry_budget=0, max_cost=0.01,
        max_actions=3, claim_id=run.claim_id,
    )
    result = run_task(planner_task, run, executor)
    results = list(state.get("results", [])) + [result]
    if result.status != TaskStatus.succeeded:
        return {"results": results, "stop": STOP_BY_STATUS.get(result.status, "dependency_failed"), "tasks": {}}
    return {"results": results, "tasks": holder["tasks"], "stop": None}


def _specialist_node(name: str, execute, critical: bool, toggle: str | None):
    def node(state: GraphState) -> dict:
        run: RunContext = state["run"]
        results = list(state.get("results", []))
        if state.get("stop"):
            return {}
        if toggle and toggle in run.ablate:
            results.append(_skip_result(run, name, "ablated"))
            return {"results": results}
        task = state["tasks"].get(name)
        if task is None:
            results.append(_skip_result(run, name, "not_planned"))
            return {"results": results}
        result = run_task(task, run, execute)
        results.append(result)
        if result.status == TaskStatus.succeeded:
            return {"results": results}
        if critical:
            return {"results": results, "stop": STOP_BY_STATUS.get(result.status, "dependency_failed")}
        return {"results": results}
    return node


def _single_node(state: GraphState) -> dict:
    run: RunContext = state["run"]
    task = state["tasks"]["single_agent"]
    result = run_task(task, run, single_agent.execute)
    stop = None if result.status == TaskStatus.succeeded else STOP_BY_STATUS.get(result.status, "dependency_failed")
    return {"results": list(state.get("results", [])) + [result], "stop": stop}


def _finalize_node(state: GraphState) -> dict:
    run: RunContext = state["run"]
    stop = state.get("stop")
    if stop == "cancelled" or run.is_cancelled():
        run.stop_reason = run.stop_reason or "cancelled"
    elif stop and not run.stop_reason:
        run.stop_reason = stop
    run.state.seal()
    return {"stop": stop}


def _after(next_node: str):
    def route(state: GraphState) -> str:
        return "finalize" if state.get("stop") else next_node
    return route


def build_investigation_graph():
    graph = StateGraph(GraphState)
    graph.add_node("plan", _plan_node)
    graph.add_node("single_agent", _single_node)
    graph.add_node("finalize", _finalize_node)
    for name, execute, critical, toggle in SPECIALISTS:
        graph.add_node(name, _specialist_node(name, execute, critical, toggle))

    def entry(state: GraphState) -> str:
        return "single_agent" if state.get("mode") == "single_agent" else "plan"

    graph.add_conditional_edges(START, entry, {"single_agent": "single_agent", "plan": "plan"})
    chain = ["plan"] + [name for name, *_ in SPECIALISTS]
    for current, nxt in zip(chain, chain[1:] + ["finalize"]):
        graph.add_conditional_edges(current, _after(nxt), {nxt: nxt, "finalize": "finalize"})
    graph.add_edge("single_agent", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


def now() -> float:
    return time.time()
