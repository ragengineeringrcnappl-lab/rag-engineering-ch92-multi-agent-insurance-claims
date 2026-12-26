"""Helpers shared by the specialist agents. Pure functions plus one emit helper that goes through the
ToolGateway, so every evidence write is permission-checked, budgeted and audited like any other call.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from app.ingestion.facts import extract_facts, split_sentences
from app.models import EvidenceObject, Locator
from app.orchestration.context import ToolGateway
from app.security.redaction import redact

PERIL_TERMS: dict[str, str] = {
    "water_discharge": "sudden accidental discharge water plumbing burst pipe",
    "flood": "flood surface water",
    "sewer_backup": "water backup sewer drain",
    "theft": "theft bicycle stolen personal property",
    "fire": "fire smoke",
}


def evidence_id(agent_id: str, doc_id: str, section: str, page: int, sentence: str) -> str:
    digest = hashlib.sha256(f"{agent_id}|{doc_id}|{section}|{page}|{sentence}".encode("utf-8")).hexdigest()
    return f"ev-{digest[:16]}"


def evidence_from_hits(
    hits: list[dict[str, Any]],
    *,
    agent_id: str,
    claim_id: str,
    method_for: Callable[[dict[str, Any]], str],
    wanted: Callable[[dict[str, Any]], bool],
) -> list[EvidenceObject]:
    """Turn retrieved chunks into sentence-level evidence. Sentences without wanted facts are dropped."""
    out: list[EvidenceObject] = []
    seen: set[str] = set()
    for hit in hits:
        for sentence in split_sentences(hit["content"]):
            facts = extract_facts(sentence, hit["doc_type"])
            if not facts or not wanted(facts):
                continue
            eid = evidence_id(agent_id, hit["doc_id"], hit["section"], hit["page"], sentence)
            if eid in seen:
                continue
            seen.add(eid)
            out.append(EvidenceObject(
                evidence_id=eid,
                claim_id=claim_id,
                source_id=hit["doc_id"],
                source_version=hit["source_version"],
                locator=Locator(section=hit["section"], page=hit["page"]),
                quoted_text=redact(sentence),
                extraction_method=method_for(facts),
                confidence=0.9 if "clause" in facts or "topic" in facts else 0.6,
                access_scope=hit["access_scope"],
                agent_id=agent_id,
                facts=facts,
                doc_type=hit["doc_type"],
            ))
    return out


def method_for(facts: dict[str, Any]) -> str:
    if "clause" in facts:
        return "clause_rule"
    if facts.get("topic") == "date" or facts.get("topic") == "policy_period":
        return "date_rule"
    if facts.get("topic") == "amount":
        return "amount_rule"
    return "keyword_match"


def emit(gateway: ToolGateway, evidence: list[EvidenceObject]) -> list[str]:
    """Append new evidence to shared state. Ids already present (from an earlier attempt) are skipped."""
    written: list[str] = []
    for item in evidence:
        if gateway.run.state.get_evidence(item.evidence_id) is not None:
            written.append(item.evidence_id)
            continue
        gateway.call("state.append", kind="evidence", payload=item.model_dump(mode="json"))
        written.append(item.evidence_id)
    return written
