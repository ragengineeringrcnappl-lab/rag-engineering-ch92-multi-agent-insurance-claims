"""Baseline A: one RAG agent with sequential tools (PRD section 6).

It makes one retrieval call over the whole claim scope with a small top-k, extracts facts with the
same rules as the specialists, and decides alone. It has no verifier and no conflict detector, so
its findings are published unverified. It exists to measure what the multi-agent split buys.
"""

from __future__ import annotations

from app.agents.supervisor_agent import decide
from app.agents.toolkit import emit, evidence_from_hits, method_for
from app.models import AgentTask, Finding
from app.orchestration.context import AgentOutput, ToolGateway
from app.security.permissions import AGENT_MANIFEST

AGENT_TYPE = "single_agent"
AGENT_ID = f"agent:{AGENT_TYPE}"
BASELINE_TOP_K = 4


def execute(task: AgentTask, gateway: ToolGateway) -> AgentOutput:
    run = gateway.run
    peril = run.claim["loss_type"]
    hits = gateway.call("index.search", doc_types=AGENT_MANIFEST[AGENT_TYPE]["doc_types"],
                        query=task.search_terms, k=BASELINE_TOP_K)
    evidence = evidence_from_hits(
        hits, agent_id=AGENT_ID, claim_id=task.claim_id, method_for=method_for,
        wanted=lambda f: f.get("topic") in ("policy_period", "amount", "date")
        or (f.get("clause") is not None and f.get("peril") == peril),
    )
    ids = emit(gateway, evidence)
    views = [e.model_dump(mode="json") for e in evidence]
    decision = decide(run.claim, views, [], adjuster_present=any(h["doc_type"] == "adjuster_report" for h in hits))
    published: list[str] = []
    if decision.evidence_ids or decision.verdict == "insufficient_evidence":
        gateway.call("state.append", kind="finding", payload=Finding(
            finding_id="F-overall", claim_id=run.claim_id, peril=peril, verdict=decision.verdict,
            statement=decision.statement, evidence_ids=decision.evidence_ids, unverified=True,
        ).model_dump(mode="json"))
        published.append(decision.statement)
    return AgentOutput(evidence_ids=ids, findings=published, limitations=decision.unresolved)
