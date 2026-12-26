"""Rule-based fact extraction from single sentences. No LLM is involved, so the same text always
yields the same facts and the result can be tested exactly.

Facts used downstream:
  clause   grant | exclusion | endorsement_grant | limit_change
  peril    water_discharge | flood | sewer_backup | theft | fire
  limit    integer amount in dollars (first dollar amount in the sentence)
  topic    policy_period (start, end) | date (event, date) | amount (amount)
"""

from __future__ import annotations

import re
from typing import Any

PERIL_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("sewer_backup", re.compile(r"water backup|sewer|sump|floor drain", re.I)),
    ("flood", re.compile(r"\bflood|surface water", re.I)),
    ("water_discharge", re.compile(r"discharge of water|water losses|burst|pipe|plumbing", re.I)),
    ("theft", re.compile(r"\btheft|stolen|bicycle|jewel", re.I)),
    ("fire", re.compile(r"\bfire\b|smoke", re.I)),
]
_LIMIT = re.compile(r"\$([\d,]+)")
_ISO = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_PERIOD = re.compile(r"Policy period (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text.strip()) if s.strip()]


def detect_peril(sentence: str) -> str | None:
    for peril, pattern in PERIL_RULES:
        if pattern.search(sentence):
            return peril
    return None


def extract_facts(sentence: str, doc_type: str) -> dict[str, Any]:
    facts: dict[str, Any] = {}

    period = _PERIOD.search(sentence)
    if period:
        facts.update(topic="policy_period", start=period.group(1), end=period.group(2))
        return facts

    lowered = sentence.lower()
    if "amount" in lowered or re.search(r"\btotal\b", lowered):
        amount = _LIMIT.search(sentence)
        if amount:
            facts.update(topic="amount", amount=int(amount.group(1).replace(",", "")))
            return facts

    date = _ISO.search(sentence)
    if date and re.search(r"loss date|date of loss|occurred|reported|inspect", lowered):
        event = "loss" if re.search(r"loss date|date of loss|occurred", lowered) else (
            "inspection" if "inspect" in lowered else "report"
        )
        facts.update(topic="date", event=event, date=date.group(1))
        return facts

    peril = detect_peril(sentence)
    if peril is None:
        return {}

    if re.search(r"do not cover|not covered|exclude|exclusion", lowered):
        clause = "exclusion"
    elif re.search(r"changed to|reduced to|replaced by", lowered):
        clause = "limit_change"
    elif doc_type == "endorsement" and re.search(r"adds|covers|coverage|covered", lowered):
        clause = "endorsement_grant"
    elif re.search(r"\bcovered\b|\bcovers\b|\bcoverage\b", lowered):
        clause = "grant"
    else:
        return {"topic": "cause", "peril": peril}

    facts.update(clause=clause, peril=peril)
    limit = _LIMIT.search(sentence)
    if limit:
        facts["limit"] = int(limit.group(1).replace(",", ""))
    return facts
