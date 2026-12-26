"""Supervisor: synthesises the investigation brief from verified evidence.

The supervisor is the only agent that publishes findings, and it can publish only what it can
cite. A finding is rejected unless every evidence id it cites is in shared state and verified
(when the verifier is enabled). Final decisions stay with a claims professional: the supervisor
produces a verdict *recommendation* with reasons and open questions, never an approval or payment.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models import AgentTask, Conflict, Finding
from app.orchestration.context import AgentOutput, ToolGateway

AGENT_TYPE = "supervisor"
PERIL_LABEL = {
    "water_discharge": "Sudden discharge of water from plumbing",
    "flood": "Flood or surface water",
    "sewer_backup": "Water backup through sewers or drains",
    "theft": "Theft",
    "fire": "Fire",
}


@dataclass
class Decision:
    verdict: str
    statement: str
    evidence_ids: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)


def _where(view: dict) -> str:
    return f"{view['source_id']} {view['locator']['section']} p.{view['locator']['page']}"


def decide(claim: dict, evidence: list[dict], conflicts: list[Conflict], adjuster_present: bool) -> Decision:
    """Pure decision rules. `evidence` holds the evidence views the supervisor is allowed to use."""
    peril = claim["loss_type"]
    label = PERIL_LABEL.get(peril, peril)
    loss_date = claim["loss_date"]

    periods = [e for e in evidence if e["facts"].get("topic") == "policy_period"]
    if periods:
        start, end = periods[0]["facts"]["start"], periods[0]["facts"]["end"]
        if not (start <= loss_date <= end):
            return Decision("excluded", f"Loss on {loss_date} is outside the policy period {start} to {end}.",
                            [p["evidence_id"] for p in periods])

    exclusions = [e for e in evidence if e["facts"].get("clause") == "exclusion" and e["facts"].get("peril") == peril]
    grants = [e for e in evidence if e["facts"].get("clause") in ("grant", "endorsement_grant")
              and e["facts"].get("peril") == peril]
    endorsement_grants = [e for e in grants if e["facts"].get("clause") == "endorsement_grant"]
    if exclusions and not endorsement_grants:
        return Decision("excluded", f"{label} is excluded by the policy wording.",
                        [e["evidence_id"] for e in exclusions])

    if not grants:
        return Decision("insufficient_evidence", f"No verified coverage grant was found for {label.lower()}.",
                        [], [f"no verified coverage grant for {peril}"])

    if conflicts:
        ids = sorted({i for c in conflicts for i in c.evidence_ids})
        return Decision("needs_review", f"Conflicting clauses apply to {label.lower()}; a human must decide.",
                        ids, [c.description for c in conflicts])

    grant_ids = [g["evidence_id"] for g in grants]
    if not adjuster_present:
        return Decision("needs_review", f"{label} appears to be covered, but no adjuster report is on file.",
                        grant_ids, ["adjuster report missing"])

    limited = [g for g in endorsement_grants + grants if "limit" in g["facts"]]
    if limited:
        limit = limited[0]["facts"]["limit"]
        statement = f"{label} is covered up to ${limit:,} under {_where(limited[0])}."
    else:
        statement = f"{label} is covered under {_where(grants[0])}."
    return Decision("covered", statement, grant_ids)


def execute(task: AgentTask, gateway: ToolGateway) -> AgentOutput:
    run = gateway.run
    snapshot = gateway.call("state.read")
    verifier_on = "verifier" not in run.ablate
    verification = snapshot["verification"]
    merged = set(snapshot["merged_duplicates"])

    usable = []
    for item in snapshot["evidence"]:
        if item["evidence_id"] in merged:
            continue
        status = verification.get(item["evidence_id"])
        if verifier_on and status != "verified":
            continue
        if status == "rejected":
            continue
        usable.append(item)

    conflicts = [Conflict.model_validate(c) for c in snapshot["conflicts"]]
    adjuster_present = not any(
        "no adjuster report" in lim for t in snapshot["tasks"] if t["agent_type"] == "document_examiner"
        for lim in t["limitations"]
    )
    decision = decide(run.claim, usable, conflicts, adjuster_present)

    published: list[str] = []
    rejected: list[str] = []
    verified_ids = {i for i, s in verification.items() if s == "verified"}
    unsupported = decision.verdict != "insufficient_evidence" and not decision.evidence_ids
    unsupported = unsupported or (verifier_on and any(i not in verified_ids for i in decision.evidence_ids))
    if unsupported:
        rejected.append("overall verdict cites no verified evidence")
    else:
        gateway.call("state.append", kind="finding", payload=Finding(
            finding_id="F-overall", claim_id=run.claim_id, peril=run.claim["loss_type"],
            verdict=decision.verdict, statement=decision.statement, evidence_ids=decision.evidence_ids,
            unverified=not verifier_on,
        ).model_dump(mode="json"))
        published.append(decision.statement)

    for item in usable:
        if item["evidence_id"] not in decision.evidence_ids or not item["facts"].get("clause"):
            continue
        verdict = {"grant": "covered", "endorsement_grant": "covered", "exclusion": "excluded",
                   "limit_change": "needs_review"}[item["facts"]["clause"]]
        statement = f"{item['quoted_text']} ({_where(item)})"
        gateway.call("state.append", kind="finding", payload=Finding(
            finding_id=f"F-{item['evidence_id'][3:11]}", claim_id=run.claim_id, peril=run.claim["loss_type"],
            verdict=verdict, statement=statement, evidence_ids=[item["evidence_id"]],
            unverified=not verifier_on,
        ).model_dump(mode="json"))
        published.append(statement)

    for text in decision.unresolved:
        gateway.call("state.append", kind="limitation", payload={"text": text[:300]})

    return AgentOutput(evidence_ids=decision.evidence_ids, findings=published,
                       limitations=decision.unresolved + rejected)
