"""Conflict detector: surfaces contradictions between verified facts. It never resolves them.

Three kinds of conflict are reported for human review:
  limit        two verified limits for the loss peril that disagree (policy vs endorsement, for example)
  grant_vs_exclusion   a verified grant and a verified exclusion for the same peril
  date         the loss date in the claim record differs from a verified loss date in the documents
"""

from __future__ import annotations

import hashlib

from app.models import AgentTask, Conflict
from app.orchestration.context import AgentOutput, ToolGateway

AGENT_TYPE = "conflict_detector"


def _cid(kind: str, ids: list[str]) -> str:
    return "cf-" + hashlib.sha256((kind + "|" + "|".join(sorted(ids))).encode("utf-8")).hexdigest()[:14]


def detect(claim: dict, verified: list[dict]) -> list[Conflict]:
    """`verified` is a list of {evidence_id, source_id, facts} for evidence whose status is verified."""
    peril = claim["loss_type"]
    out: list[Conflict] = []
    limits = [v for v in verified if v["facts"].get("peril") == peril and "limit" in v["facts"]
              and v["facts"].get("clause") in ("grant", "endorsement_grant", "limit_change")]
    values = {v["facts"]["limit"] for v in limits}
    sources = {v["source_id"] for v in limits}
    if len(values) > 1 and len(sources) > 1:
        ids = [v["evidence_id"] for v in limits]
        out.append(Conflict(conflict_id=_cid("limit", ids), claim_id=claim["claim_id"], topic="limit", evidence_ids=ids,
                            description=f"Verified {peril} limits disagree: {', '.join(f'${x:,}' for x in sorted(values))}."))

    grants = [v for v in verified if v["facts"].get("peril") == peril and v["facts"].get("clause") in ("grant", "endorsement_grant")]
    excl = [v for v in verified if v["facts"].get("peril") == peril and v["facts"].get("clause") == "exclusion"]
    if grants and excl and not any(g["facts"].get("clause") == "endorsement_grant" for g in grants):
        ids = [g["evidence_id"] for g in grants] + [x["evidence_id"] for x in excl]
        out.append(Conflict(conflict_id=_cid("grant_vs_exclusion", ids), claim_id=claim["claim_id"],
                            topic="grant_vs_exclusion", evidence_ids=ids,
                            description=f"A grant and an exclusion both apply to {peril} with no endorsement to reconcile them."))

    loss_dates = [v for v in verified if v["facts"].get("topic") == "date" and v["facts"].get("event") == "loss"]
    mismatched = [v for v in loss_dates if v["facts"]["date"] != claim["loss_date"]]
    if mismatched:
        ids = [v["evidence_id"] for v in mismatched]
        out.append(Conflict(conflict_id=_cid("date", ids), claim_id=claim["claim_id"], topic="date", evidence_ids=ids,
                            description=f"Loss date in the claim record ({claim['loss_date']}) differs from the documents."))
    return out


def execute(task: AgentTask, gateway: ToolGateway) -> AgentOutput:
    run = gateway.run
    snapshot = gateway.call("state.read")
    verification = snapshot["verification"]
    verified = [e for e in snapshot["evidence"] if verification.get(e["evidence_id"]) == "verified"]
    existing = {c["conflict_id"] for c in snapshot["conflicts"]}
    ids: list[str] = []
    for conflict in detect(run.claim, verified):
        ids.append(conflict.conflict_id)
        if conflict.conflict_id not in existing:
            gateway.call("state.append", kind="conflict", payload=conflict.model_dump(mode="json"))
    return AgentOutput(evidence_ids=[], findings=ids, limitations=[])
