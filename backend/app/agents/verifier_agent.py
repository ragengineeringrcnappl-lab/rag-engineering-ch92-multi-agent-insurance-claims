"""Evidence verifier: the gate between specialists and the supervisor.

For every evidence object it re-reads the source at the claimed locator and rejects anything that:
  fabricated_locator      the (doc, section, page) does not exist
  quarantined_source      the chunk was quarantined as suspected prompt injection
  inaccessible_source     the source belongs to another claim or policy
  access_scope_mismatch   the scope recorded by the specialist differs from the source
  version_mismatch        the document version changed since the specialist read it
  quote_not_in_source     the quoted sentence is not in the source text
It also merges exact duplicates (same source, locator and quote) into one canonical record,
keeping every duplicate id, so provenance is never lost.
"""

from __future__ import annotations

from collections import defaultdict

from app.models import AgentTask, EvidenceObject
from app.orchestration.context import AgentOutput, ToolGateway
from app.security.redaction import redact

AGENT_TYPE = "verifier"
AGENT_ID = f"agent:{AGENT_TYPE}"


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def find_duplicate_groups(evidence: list[EvidenceObject]) -> list[list[EvidenceObject]]:
    groups: dict[tuple, list[EvidenceObject]] = defaultdict(list)
    for item in evidence:
        key = (item.source_id, item.locator.section, item.locator.page, _norm(item.quoted_text))
        groups[key].append(item)
    return [g for g in groups.values() if len(g) > 1]


def verify_one(item: EvidenceObject, chunk: dict | None, claim_id: str, policy_id: str) -> str | None:
    """Return None when the evidence is verified, otherwise the rejection reason."""
    if chunk is None:
        return "fabricated_locator"
    if chunk.get("quarantined"):
        return "quarantined_source"
    if chunk["policy_id"] != policy_id or item.claim_id != claim_id or chunk["claim_id"] not in (None, claim_id):
        return "inaccessible_source"
    if chunk["access_scope"] != item.access_scope:
        return "access_scope_mismatch"
    if chunk["source_version"] != item.source_version:
        return "version_mismatch"
    if _norm(redact(item.quoted_text)) not in _norm(redact(chunk["content"])):
        return "quote_not_in_source"
    return None


def execute(task: AgentTask, gateway: ToolGateway) -> AgentOutput:
    run = gateway.run
    evidence = [e for e in run.state.evidence()]
    already = {r["evidence_id"] for r in run.state.of_kind("verification")}
    merged = run.state.merged_duplicates()
    limitations: list[str] = []

    for group in find_duplicate_groups([e for e in evidence if e.evidence_id not in merged]):
        canonical, duplicates = group[0], group[1:]
        gateway.call("state.append", kind="merge", payload={
            "canonical_id": canonical.evidence_id,
            "duplicate_ids": [d.evidence_id for d in duplicates],
            "rule": "same source_id, locator and normalised quote",
        })
        run.duplicates_merged += len(duplicates)
    merged = run.state.merged_duplicates()

    fetched: dict[tuple, dict | None] = {}
    verified_ids: list[str] = []
    for item in evidence:
        if item.evidence_id in merged or item.evidence_id in already:
            if item.evidence_id in already and run.state.verification_status(item.evidence_id) == "verified":
                verified_ids.append(item.evidence_id)
            continue
        key = (item.source_id, item.locator.section, item.locator.page)
        if key not in fetched:
            fetched[key] = gateway.call("index.fetch", doc_id=item.source_id,
                                        section=item.locator.section, page=item.locator.page)
        reason = verify_one(item, fetched[key], run.claim_id, run.policy_id)
        if reason is None:
            gateway.call("state.append", kind="verification",
                         payload={"evidence_id": item.evidence_id, "status": "verified", "reason": None})
            verified_ids.append(item.evidence_id)
        else:
            gateway.call("state.append", kind="verification",
                         payload={"evidence_id": item.evidence_id, "status": "rejected", "reason": reason})
            run.rejected_evidence += 1
            limitations.append(f"rejected {item.evidence_id}: {reason}")

    return AgentOutput(evidence_ids=verified_ids, limitations=limitations)
