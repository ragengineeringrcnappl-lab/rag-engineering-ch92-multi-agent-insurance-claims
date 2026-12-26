"""Run context, tool gateway and the errors that drive the task runner.

Every agent call goes through ToolGateway.call(). The gateway is the single place that checks:
permissions (manifest and task grant), cancellation, deadline, action budget, task cost budget,
run cost budget, and (in dev) fault injection. Agents never touch the index or the state directly.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.models import AgentTask
from app.security.permissions import TOOL_COSTS, authorize


class TransientToolError(Exception):
    """A retriable failure, such as a dropped connection. The task runner may retry."""


class BudgetExceeded(Exception):
    def __init__(self, kind: str):
        super().__init__(f"{kind} budget exhausted")
        self.kind = kind


class DeadlineExceeded(Exception):
    pass


class RunCancelled(Exception):
    pass


@dataclass
class AgentOutput:
    evidence_ids: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


@dataclass
class RunContext:
    run_id: str
    claim: dict[str, Any]
    state: Any                               # SharedState
    index: Any                               # Index (memory or pgvector)
    clock: Callable[[], float]
    is_cancelled: Callable[[], bool]
    run_deadline: float
    run_budget: float
    fault_plan: dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0
    run_cost: float = 0.0
    tool_calls: int = 0
    retries: int = 0
    duplicates_merged: int = 0
    rejected_evidence: int = 0
    stop_reason: str | None = None
    ablate: set[str] = field(default_factory=set)
    query_k: int = 5
    quarantined_chunks: int = 0
    max_cost_per_task: float = 0.02

    @property
    def claim_id(self) -> str:
        return self.claim["claim_id"]

    @property
    def policy_id(self) -> str:
        return self.claim["policy_id"]


class ToolGateway:
    """Per-task facade over the run's tools. Agents receive only this object."""

    def __init__(self, run: RunContext, task: AgentTask, agent_id: str):
        self.run = run
        self.task = task
        self.agent_id = agent_id
        self.task_cost = 0.0
        self.actions = 0

    def _check_live(self) -> None:
        if self.run.is_cancelled():
            raise RunCancelled()
        if self.run.clock() >= min(self.task.deadline, self.run.run_deadline):
            raise DeadlineExceeded()

    def call(self, tool: str, **kwargs: Any) -> Any:
        try:
            authorize(self.task.agent_type, tool, self.task.allowed_tools)
        except Exception:
            self.run.state.append(self.agent_id, "tool_denied", {"tool": tool, "task_id": self.task.task_id})
            raise
        self._check_live()

        self.actions += 1
        if self.actions > self.task.max_actions:
            raise BudgetExceeded("action")
        cost = TOOL_COSTS[tool]
        if self.task_cost + cost > self.task.max_cost + 1e-12:
            raise BudgetExceeded("task_cost")
        if self.run.run_cost + cost > self.run.run_budget + 1e-12:
            self.run.stop_reason = "budget_exhausted"
            raise BudgetExceeded("run_cost")

        if tool == "index.search" and self.run.fault_plan.get(self.task.agent_type, 0) > 0:
            self.run.fault_plan[self.task.agent_type] -= 1
            raise TransientToolError(f"injected transient failure for {self.task.agent_type}")

        if self.run.latency_ms:
            time.sleep(self.run.latency_ms / 1000)
            self._check_live()

        self.task_cost += cost
        self.run.run_cost += cost
        self.run.tool_calls += 1
        return self._dispatch(tool, **kwargs)

    def _dispatch(self, tool: str, **kwargs: Any) -> Any:
        run = self.run
        if tool == "claim.lookup":
            return dict(run.claim)
        if tool == "index.search":
            return run.index.search(
                claim_id=run.claim_id, policy_id=run.policy_id,
                doc_types=kwargs["doc_types"], query=kwargs["query"], k=kwargs.get("k", run.query_k),
            )
        if tool == "index.fetch":
            return run.index.fetch(kwargs["doc_id"], kwargs["section"], kwargs["page"])
        if tool == "state.read":
            return run.state.snapshot()
        if tool == "state.append":
            return run.state.append(self.agent_id, kwargs["kind"], kwargs["payload"])
        raise ValueError(f"unknown tool {tool}")
