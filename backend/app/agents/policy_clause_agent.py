"""Policy clause specialist: coverage grants, exclusions and policy period from the policy wording."""

from __future__ import annotations

from app.agents.toolkit import emit, evidence_from_hits, method_for
from app.models import AgentTask
from app.orchestration.context import AgentOutput, ToolGateway
from app.security.permissions import AGENT_MANIFEST

AGENT_TYPE = "policy_clause"
AGENT_ID = f"agent:{AGENT_TYPE}"


def execute(task: AgentTask, gateway: ToolGateway) -> AgentOutput:
    peril = gateway.run.claim["loss_type"]
    hits = gateway.call("index.search", doc_types=AGENT_MANIFEST[AGENT_TYPE]["doc_types"],
                        query=task.search_terms, k=gateway.run.query_k)
    evidence = evidence_from_hits(
        hits, agent_id=AGENT_ID, claim_id=task.claim_id, method_for=method_for,
        wanted=lambda f: f.get("topic") == "policy_period"
        or (f.get("clause") in ("grant", "exclusion") and f.get("peril") == peril),
    )
    ids = emit(gateway, evidence)
    limitations = [] if any(e.facts.get("clause") == "grant" for e in evidence) else [
        f"no policy coverage grant found for {peril}"]
    return AgentOutput(evidence_ids=ids, limitations=limitations)
