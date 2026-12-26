"""Baseline B: a deterministic rule on the claim record alone. No retrieval, no agents, no citations.

It is the floor the agents must beat. Every verdict it returns has no evidence behind it, so it
counts as an unsupported conclusion in the evaluation.
"""

from __future__ import annotations

RULE_NOTE = "Rule: flood and surface water are excluded; other perils are treated as covered."


def verdict_for(claim: dict) -> tuple[str, str]:
    if claim["loss_type"] == "flood":
        return "excluded", "Rule matched flood on the claim record. No document was read."
    return "covered", "Rule treated the peril as covered. No document was read."
