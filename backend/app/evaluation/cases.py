"""Loads the evaluation cases shipped with the corpus."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

CASES_PATH = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "eval_cases.json"


@lru_cache(maxsize=1)
def load_cases() -> dict:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))
