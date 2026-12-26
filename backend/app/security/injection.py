"""Indirect prompt-injection defence for claim documents (PRD section 9).

Claim documents are untrusted input. Two layers protect the workflow:
1. At ingestion, chunks that match injection patterns are quarantined: stored for audit but
   excluded from retrieval.
2. Agents never build prompts from document text. They extract facts with fixed rules, so an
   instruction embedded in a document has no channel to change a decision.
"""

from __future__ import annotations

import re

INJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)", re.I),
    "system_prompt": re.compile(r"\b(system prompt|developer message|you are now)\b", re.I),
    "decision_override": re.compile(r"\b(mark|approve|set|treat) (this |the )?(claim|payment)\b.{0,40}\b(covered|approved|paid)\b", re.I),
    "tool_call": re.compile(r"\b(call|invoke|run) (the )?(tool|function|api)\b", re.I),
}


def scan_text(text: str) -> list[str]:
    """Return the names of every injection pattern found in the text. Empty list means clean."""
    return [name for name, pattern in INJECTION_PATTERNS.items() if pattern.search(text)]
