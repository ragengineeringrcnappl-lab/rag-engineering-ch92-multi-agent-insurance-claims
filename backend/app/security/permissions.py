"""Least-privilege tool manifest for every agent (PRD section 9).

Each agent type can call only the tools listed here. A task handed out by the planner may
grant a subset of its agent's tools, never more, so no specialist can escalate another's
permissions. The ToolGateway in app/orchestration/context.py enforces both rules on every call.
The control plane publishes this manifest at GET /v1/agents so auditors can review it.
"""

from __future__ import annotations

from typing import Final

TOOL_COSTS: Final[dict[str, float]] = {
    "claim.lookup": 0.0005,
    "index.search": 0.004,
    "index.fetch": 0.001,
    "state.read": 0.0,
    "state.append": 0.0,
}

AGENT_MANIFEST: Final[dict[str, dict]] = {
    "planner": {
        "tools": ["claim.lookup"],
        "critical": True,
        "doc_types": [],
        "purpose": "Decomposes the claim question into bounded tasks. Calls no index.",
    },
    "policy_clause": {
        "tools": ["index.search", "state.append"],
        "critical": True,
        "doc_types": ["policy_form", "declarations"],
        "purpose": "Finds coverage grants, exclusions and policy period in the policy wording.",
    },
    "endorsement": {
        "tools": ["index.search", "state.append"],
        "critical": False,
        "doc_types": ["endorsement"],
        "purpose": "Reviews endorsements attached to the policy; they can add coverage or change limits.",
    },
    "document_examiner": {
        "tools": ["index.search", "state.append"],
        "critical": False,
        "doc_types": ["adjuster_report", "repair_invoice", "photo_log"],
        "purpose": "Inspects claim documents for cause of loss, amounts and missing evidence.",
    },
    "chronology": {
        "tools": ["index.search", "state.append"],
        "critical": False,
        "doc_types": ["adjuster_report", "correspondence", "declarations"],
        "purpose": "Extracts dated events (loss, report, inspection) and checks them against the policy period.",
    },
    "verifier": {
        "tools": ["index.fetch", "state.read", "state.append"],
        "critical": True,
        "doc_types": [],
        "purpose": "Re-reads every source locator and rejects fabricated, inaccessible or mismatched evidence.",
    },
    "conflict_detector": {
        "tools": ["state.read", "state.append"],
        "critical": False,
        "doc_types": [],
        "purpose": "Surfaces contradictory limits, clauses and dates. Never resolves them silently.",
    },
    "single_agent": {
        "tools": ["claim.lookup", "index.search", "state.append"],
        "critical": True,
        "doc_types": ["policy_form", "declarations", "endorsement", "adjuster_report", "repair_invoice", "photo_log", "correspondence"],
        "purpose": "Baseline: one agent holds every read tool and runs the whole investigation sequentially, without a verifier.",
    },
    "supervisor": {
        "tools": ["claim.lookup", "state.read", "state.append"],
        "critical": True,
        "doc_types": [],
        "purpose": "Synthesises only verified findings into the investigation brief for a human reviewer.",
    },
}


class PermissionViolation(Exception):
    """An agent asked for a tool outside its manifest, or a task tried to escalate permissions."""


def manifest_tools(agent_type: str) -> set[str]:
    if agent_type not in AGENT_MANIFEST:
        raise PermissionViolation(f"unknown agent type {agent_type!r}")
    return set(AGENT_MANIFEST[agent_type]["tools"])


def validate_task_grant(agent_type: str, allowed_tools: list[str]) -> None:
    """Reject a task whose tool grant is wider than the agent's manifest."""
    extra = set(allowed_tools) - manifest_tools(agent_type)
    if extra:
        raise PermissionViolation(f"{agent_type} may not be granted {sorted(extra)}")


def authorize(agent_type: str, tool: str, task_allowed: list[str]) -> None:
    """Both the manifest and the task's own grant must allow the tool."""
    if tool not in manifest_tools(agent_type):
        raise PermissionViolation(f"{agent_type} is not permitted to call {tool}")
    if tool not in task_allowed:
        raise PermissionViolation(f"task does not grant {tool} to {agent_type}")
