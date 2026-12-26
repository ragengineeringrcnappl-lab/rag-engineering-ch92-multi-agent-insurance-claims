"""Ingestion pipeline: validate the corpus, scan for injection, chunk, embed and write.

Stages: load -> validate (pydantic) -> scan (quarantine) -> chunk (LangChain splitter) ->
embed (embedder) -> upsert (per document, transactional, idempotent by content hash).
The same chunk records feed the in-memory index used by unit tests and the pgvector index.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.ingestion.chunking import chunk_text
from app.security.injection import scan_text

DocType = Literal[
    "policy_form", "declarations", "endorsement", "adjuster_report",
    "repair_invoice", "photo_log", "correspondence",
]
POLICY_DOC_TYPES = {"policy_form", "declarations", "endorsement"}


class Section(BaseModel):
    section: str = Field(min_length=1, max_length=120)
    page: int = Field(ge=1, le=500)
    text: str = Field(min_length=1, max_length=4000)


class Document(BaseModel):
    doc_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,64}$")
    policy_id: str
    claim_id: str | None = None
    doc_type: DocType
    title: str
    source_version: str
    synthetic: bool = True
    sections: list[Section] = Field(min_length=1)


class Policy(BaseModel):
    policy_id: str
    product: str
    status: Literal["active", "expired"]
    valid_from: str
    valid_to: str


class Claim(BaseModel):
    claim_id: str = Field(pattern=r"^CLM-\d{4}$")
    policy_id: str
    claimant_ref: str
    loss_date: str
    reported_date: str
    loss_type: Literal["water_discharge", "flood", "sewer_backup", "theft", "fire"]
    loss_description: str
    amount_claimed: float = Field(ge=0)
    assigned_analyst: str
    status: Literal["open", "closed"] = "open"


class Corpus(BaseModel):
    corpus_version: str
    synthetic_notice: str
    policies: list[Policy]
    claims: list[Claim]
    documents: list[Document]


class ChunkRecord(BaseModel):
    doc_id: str
    chunk_index: int
    section: str
    page: int
    policy_id: str
    claim_id: str | None
    doc_type: str
    access_scope: Literal["policy_docs", "claim_docs"]
    source_version: str
    content: str
    quarantined: bool = False
    quarantine_reasons: list[str] = Field(default_factory=list)


class CorpusError(Exception):
    """The corpus failed validation. The message names the first problem found."""


def load_corpus(path: str | Path) -> Corpus:
    raw: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        corpus = Corpus.model_validate(raw)
    except ValueError as exc:
        raise CorpusError(str(exc)) from exc
    validate_references(corpus)
    return corpus


def validate_references(corpus: Corpus) -> None:
    policy_ids = {p.policy_id for p in corpus.policies}
    claim_ids = {c.claim_id for c in corpus.claims}
    for claim in corpus.claims:
        if claim.policy_id not in policy_ids:
            raise CorpusError(f"{claim.claim_id} references unknown policy {claim.policy_id}")
    seen: set[str] = set()
    for doc in corpus.documents:
        if doc.doc_id in seen:
            raise CorpusError(f"duplicate doc_id {doc.doc_id}")
        seen.add(doc.doc_id)
        if doc.policy_id not in policy_ids:
            raise CorpusError(f"{doc.doc_id} references unknown policy {doc.policy_id}")
        if doc.claim_id is not None and doc.claim_id not in claim_ids:
            raise CorpusError(f"{doc.doc_id} references unknown claim {doc.claim_id}")
        if doc.doc_type in POLICY_DOC_TYPES and doc.claim_id is not None:
            raise CorpusError(f"{doc.doc_id} is a policy document and must not name a claim")
        if doc.doc_type not in POLICY_DOC_TYPES and doc.claim_id is None:
            raise CorpusError(f"{doc.doc_id} is a claim document and must name a claim")


def content_sha256(doc: Document) -> str:
    return hashlib.sha256(json.dumps(doc.model_dump(), sort_keys=True).encode("utf-8")).hexdigest()


def build_chunks(corpus: Corpus, quarantine_enabled: bool = True) -> list[ChunkRecord]:
    """Pure function: documents -> chunk records. Suspicious chunks are kept but quarantined."""
    records: list[ChunkRecord] = []
    for doc in corpus.documents:
        access = "policy_docs" if doc.doc_type in POLICY_DOC_TYPES else "claim_docs"
        index = 0
        for section in doc.sections:
            for piece in chunk_text(section.text):
                reasons = scan_text(piece) if quarantine_enabled else []
                records.append(ChunkRecord(
                    doc_id=doc.doc_id, chunk_index=index, section=section.section, page=section.page,
                    policy_id=doc.policy_id, claim_id=doc.claim_id, doc_type=doc.doc_type,
                    access_scope=access, source_version=doc.source_version, content=piece,
                    quarantined=bool(reasons), quarantine_reasons=reasons,
                ))
                index += 1
    return records


def to_pgvector(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.8f}" for x in vector) + "]"


def ingest(pool, embedder, corpus: Corpus, embedding_model_id: str, quarantine_enabled: bool = True) -> dict:
    """Write documents and chunks to PostgreSQL. Documents whose content hash is unchanged are skipped."""
    chunks = build_chunks(corpus, quarantine_enabled)
    by_doc: dict[str, list[ChunkRecord]] = {}
    for chunk in chunks:
        by_doc.setdefault(chunk.doc_id, []).append(chunk)

    report = {"documents_total": len(corpus.documents), "documents_written": 0, "documents_skipped": 0,
              "chunks_written": 0, "chunks_quarantined": 0}
    with pool.connection() as conn:
        with conn.transaction():
            for policy in corpus.policies:
                conn.execute(
                    """INSERT INTO claims.policies (policy_id, product, status, valid_from, valid_to)
                       VALUES (%s, %s, %s, %s, %s)
                       ON CONFLICT (policy_id) DO UPDATE SET product = EXCLUDED.product, status = EXCLUDED.status,
                         valid_from = EXCLUDED.valid_from, valid_to = EXCLUDED.valid_to""",
                    (policy.policy_id, policy.product, policy.status, policy.valid_from, policy.valid_to),
                )
            for claim in corpus.claims:
                conn.execute(
                    """INSERT INTO claims.claims (claim_id, policy_id, claimant_ref, loss_date, reported_date, loss_type,
                         loss_description, amount_claimed, assigned_analyst, status)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (claim_id) DO UPDATE SET policy_id = EXCLUDED.policy_id,
                         loss_date = EXCLUDED.loss_date, reported_date = EXCLUDED.reported_date,
                         loss_type = EXCLUDED.loss_type, loss_description = EXCLUDED.loss_description,
                         amount_claimed = EXCLUDED.amount_claimed, assigned_analyst = EXCLUDED.assigned_analyst,
                         status = EXCLUDED.status""",
                    (claim.claim_id, claim.policy_id, claim.claimant_ref, claim.loss_date, claim.reported_date,
                     claim.loss_type, claim.loss_description, claim.amount_claimed, claim.assigned_analyst, claim.status),
                )
            for doc in corpus.documents:
                digest = content_sha256(doc)
                row = conn.execute("SELECT sha256 FROM claims.documents WHERE doc_id = %s", (doc.doc_id,)).fetchone()
                if row and row["sha256"] == digest:
                    report["documents_skipped"] += 1
                    continue
                doc_chunks = by_doc.get(doc.doc_id, [])
                quarantined = sum(1 for c in doc_chunks if c.quarantined)
                conn.execute("DELETE FROM claims.chunks WHERE doc_id = %s", (doc.doc_id,))
                conn.execute("DELETE FROM claims.documents WHERE doc_id = %s", (doc.doc_id,))
                conn.execute(
                    """INSERT INTO claims.documents (doc_id, policy_id, claim_id, doc_type, title, source_version, sha256,
                         access_scope, embedding_model, chunk_count, quarantined_count)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (doc.doc_id, doc.policy_id, doc.claim_id, doc.doc_type, doc.title, doc.source_version, digest,
                     "policy_docs" if doc.doc_type in POLICY_DOC_TYPES else "claim_docs", embedding_model_id,
                     len(doc_chunks), quarantined),
                )
                vectors = embedder.embed_documents([c.content for c in doc_chunks]) if doc_chunks else []
                for chunk, vector in zip(doc_chunks, vectors):
                    conn.execute(
                        """INSERT INTO claims.chunks (doc_id, chunk_index, section, page, policy_id, claim_id, doc_type,
                             access_scope, source_version, content, quarantined, quarantine_reasons, embedding, embedding_model)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s)""",
                        (chunk.doc_id, chunk.chunk_index, chunk.section, chunk.page, chunk.policy_id, chunk.claim_id,
                         chunk.doc_type, chunk.access_scope, chunk.source_version, chunk.content, chunk.quarantined,
                         chunk.quarantine_reasons, to_pgvector(vector), embedding_model_id),
                    )
                report["documents_written"] += 1
                report["chunks_written"] += len(doc_chunks)
                report["chunks_quarantined"] += quarantined
    return report
