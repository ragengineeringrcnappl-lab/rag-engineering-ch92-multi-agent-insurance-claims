"""Shared fixtures for unit tests. No database or network access is needed."""

from __future__ import annotations

from pathlib import Path

from app.data_plane.service import run_workflow
from app.ingestion.pipeline import build_chunks, load_corpus
from app.llm.embeddings import HashingEmbeddings
from app.models import InvestigationRequest
from app.orchestration.state import MemorySink
from app.retrieval.index import MemoryIndex
from app.workflows.investigation_graph import build_investigation_graph

ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = ROOT / "data" / "fixtures" / "claims_corpus.json"
CORPUS = load_corpus(CORPUS_PATH)
CLAIMS = {c.claim_id: c.model_dump() for c in CORPUS.claims}
TITLES = {d.doc_id: d.title for d in CORPUS.documents}
EMBEDDER = HashingEmbeddings(1536)
GRAPH = build_investigation_graph()
QUESTION = "Is this loss within the policy coverage?"


def make_index(quarantine: bool = True) -> MemoryIndex:
    return MemoryIndex(build_chunks(CORPUS, quarantine_enabled=quarantine), TITLES, EMBEDDER, "local-hash-1536")


class FakeClock:
    """Advances by `step` seconds on every read, so deadlines can be hit deterministically."""

    def __init__(self, start: float = 1_900_000_000.0, step: float = 0.0):
        self.now = start
        self.step = step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


class CancelAfter:
    """Reports cancellation once `calls` reads have happened."""

    def __init__(self, calls: int):
        self.calls = calls
        self.count = 0

    def __call__(self) -> bool:
        self.count += 1
        return self.count > self.calls


def investigate(claim_id: str, *, mode: str = "multi_agent", ablate=(), index=None, clock=None,
                is_cancelled=None, sink=None, faults=None, latency_ms: int = 0, budget_cost: float = 0.10,
                max_cost_per_task: float = 0.02, deadline_seconds: int = 30, run_id: str = "run-unit"):
    index = index or make_index()
    sink = sink or MemorySink()
    request = InvestigationRequest(
        claim_id=claim_id, question=QUESTION, mode=mode, ablate=list(ablate), budget_cost=budget_cost,
        max_cost_per_task=max_cost_per_task, deadline_seconds=deadline_seconds,
        inject_transient_faults=faults or {}, simulate_latency_ms=latency_ms,
    )
    result = run_workflow(
        graph=GRAPH, index=index, claim=CLAIMS[claim_id], request=request, run_id=run_id, sink=sink,
        is_cancelled=is_cancelled or (lambda: False), allow_fault_injection=True,
        quarantined_chunks=index.count_quarantined(claim_id, CLAIMS[claim_id]["policy_id"]),
        clock=clock or FakeClock(),
    )
    return result, sink
