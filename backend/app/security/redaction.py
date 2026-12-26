"""Redaction of personal and financial identifiers before text enters shared agent state (PRD section 9).

Only the redacted form is stored in evidence, logs and traces. The verifier applies the same
redaction to the source before comparing quotes, so a redacted quote still verifies.
"""

from __future__ import annotations

import re

_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    (re.compile(r"(?i)\b(account|acct)([ #:]*)\d{6,17}\b"), r"\1\2[REDACTED-ACCOUNT]"),
    (re.compile(r"\b\d{10,17}\b"), "[REDACTED-NUMBER]"),
]


def redact(text: str) -> str:
    out = text
    for pattern, replacement in _RULES:
        out = pattern.sub(replacement, out)
    return out
