"""Dependency container for the data plane. Built once at startup and passed to the services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Deps:
    settings: Any
    flags: dict[str, bool]
    pool: Any
    embedder: Any
    index: Any
    audit: Any
    graph: Any
    titles: dict[str, str]
    answerer: Any = None
