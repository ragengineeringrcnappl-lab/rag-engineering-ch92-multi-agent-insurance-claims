"""Planner: decomposes one claim question into bounded tasks for the specialists.

The planner reads the claim (least privilege: claim.lookup only) and emits AgentTask objects.
Each task's tool grant is validated against the specialist's manifest, so the plan cannot
hand out more permissions than the agent type owns. Deadlines, retry, cost and action budgets
are set here and enforced by the task runner and the ToolGateway.
"""

from __future__ import annotations

import time
import uuid

from app.agents.toolkit import PERIL_TERMS
from app.models import AgentTask
from app.security.permissions import AGENT_MANIFEST, validate_task_grant

AGENT_ID = "agent:planner"
SPECIALISTS = ["policy_clause", "endorsement", "document_examiner", "chronology", "verifier", "conflict_detector", "supervisor"]
OBJECTIVES = {
    "policy_clause": "Find coverage grants, exclusions and the policy period for the loss peril.",
    "endorsement": "Find endorsements that add coverage or change limits for the loss peril.",
    "document_examiner": "Find cause of loss, amounts and whether an adjuster report exists.",
    "chronology": "Extract loss, report and inspection dates and compare them with the policy period.",
    "verifier": "Re-read every source locator and reject evidence that cannot be found in its source.",
    "conflict_detector": "Surface contradictory limits, clauses and dates without resolving them.",
    "supervisor": "Publish only verified findings and flag conflicts for human review.",
}
TASK_BUDGET_OVERRIDES = {"verifier": {"max_actions": 40, "min_cost": 0.05}}


def search_terms(agent_type: str, peril: str) -> str:
    base = PERIL_TERMS.get(peril, peril.replace("_", " "))
    extra = {
        "policy_clause": "coverage exclusion policy period limit",
        "endorsement": "endorsement coverage limit change",
        "document_examiner": "cause of loss total amount repair invoice",
        "chronology": "loss date reported inspection policy period",
        "single_agent": "coverage exclusion limit endorsement",
    }.get(agent_type, "")
    return f"{base} {extra}".strip()


def build_tasks(
    *, run_id: str, claim: dict, enabled: set[str], run_deadline: float, max_cost_per_task: float,
    task_timeout_seconds: float = 10.0, now: float | None = None,
) -> list[AgentTask]:
    """Pure planning step. Raises PermissionViolation if a grant would widen a manifest."""
    issued = time.time() if now is None else now
    peril = claim["loss_type"]
    tasks: list[AgentTask] = []
    for agent_type in SPECIALISTS:
        if agent_type not in enabled:
            continue
        tools = list(AGENT_MANIFEST[agent_type]["tools"])
        validate_task_grant(agent_type, tools)
        overrides = TASK_BUDGET_OVERRIDES.get(agent_type, {})
        cost = max(max_cost_per_task, overrides.get("min_cost", 0.0))
        tasks.append(AgentTask(
            task_id=f"task-{agent_type}-{uuid.uuid4().hex[:8]}",
            run_id=run_id,
            agent_type=agent_type,
            objective=OBJECTIVES[agent_type],
            allowed_tools=tools,
            deadline=min(run_deadline, issued + task_timeout_seconds),
            retry_budget=1,
            max_cost=cost,
            max_actions=overrides.get("max_actions", 12),
            claim_id=claim["claim_id"],
            search_terms=search_terms(agent_type, peril),
        ))
    return tasks


def execute(task: AgentTask, gateway) -> "AgentOutput":  # noqa: F821 - see app.orchestration.context
    from app.orchestration.context import AgentOutput

    claim = gateway.call("claim.lookup")
    return AgentOutput(findings=[f"plan for {claim['claim_id']} ({claim['loss_type']})"])


def build_single_task(*, run_id: str, claim: dict, run_deadline: float, max_cost: float,
                      task_timeout_seconds: float = 10.0, now: float | None = None) -> AgentTask:
    """The baseline plan: one task that holds every read tool."""
    issued = time.time() if now is None else now
    tools = list(AGENT_MANIFEST["single_agent"]["tools"])
    validate_task_grant("single_agent", tools)
    return AgentTask(
        task_id=f"task-single-{uuid.uuid4().hex[:8]}", run_id=run_id, agent_type="single_agent",
        objective="Answer the whole coverage question alone, sequentially, without a verifier.",
        allowed_tools=tools, deadline=min(run_deadline, issued + task_timeout_seconds), retry_budget=1,
        max_cost=max_cost, max_actions=12, claim_id=claim["claim_id"],
        search_terms=search_terms("single_agent", claim["loss_type"]),
    )
