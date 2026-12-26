"""Chronology specialist: dated events (loss, report, inspection) and the policy period they must fall in."""

from __future__ import annotations

from app.agents.toolkit import emit, evidence_from_hits, method_for
from app.models import AgentTask
from app.orchestration.context import AgentOutput, ToolGateway
from app.security.permissions import AGENT_MANIFEST

AGENT_TYPE = "chronology"
AGENT_ID = f"agent:{AGENT_TYPE}"


def execute(task: AgentTask, gateway: ToolGateway) -> AgentOutput:
    hits = gateway.call("index.search", doc_types=AGENT_MANIFEST[AGENT_TYPE]["doc_types"],
                        query=task.search_terms, k=gateway.run.query_k)
    evidence = evidence_from_hits(
        hits, agent_id=AGENT_ID, claim_id=task.claim_id, method_for=method_for,
        wanted=lambda f: f.get("topic") in ("date", "policy_period"),
    )
    ids = emit(gateway, evidence)
    events = sorted({e.facts.get("event") for e in evidence if e.facts.get("topic") == "date"})
    limitations = [] if "loss" in events else ["no loss date found in the documents"]
    return AgentOutput(evidence_ids=ids, limitations=limitations)
