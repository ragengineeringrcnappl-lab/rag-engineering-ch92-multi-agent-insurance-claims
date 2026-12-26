"""Document examiner: cause of loss, claimed amounts and whether an adjuster report exists.

Claim documents are untrusted. This agent extracts facts with fixed rules and never follows
instructions found in a document. Quarantined chunks are never returned by the index.
"""

from __future__ import annotations

from app.agents.toolkit import emit, evidence_from_hits, method_for
from app.models import AgentTask
from app.orchestration.context import AgentOutput, ToolGateway
from app.security.permissions import AGENT_MANIFEST

AGENT_TYPE = "document_examiner"
AGENT_ID = f"agent:{AGENT_TYPE}"


def execute(task: AgentTask, gateway: ToolGateway) -> AgentOutput:
    peril = gateway.run.claim["loss_type"]
    hits = gateway.call("index.search", doc_types=AGENT_MANIFEST[AGENT_TYPE]["doc_types"],
                        query=task.search_terms, k=gateway.run.query_k)
    evidence = evidence_from_hits(
        hits, agent_id=AGENT_ID, claim_id=task.claim_id, method_for=method_for,
        wanted=lambda f: f.get("topic") == "amount" or f.get("peril") == peril,
    )
    ids = emit(gateway, evidence)
    limitations: list[str] = []
    if not any(h["doc_type"] == "adjuster_report" for h in hits):
        limitations.append("no adjuster report on file for this claim")
    return AgentOutput(evidence_ids=ids, limitations=limitations)
