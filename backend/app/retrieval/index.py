"""Retrieval behind one interface. Two implementations:

* MemoryIndex: exact cosine search over chunk records in memory. Used by unit tests and by the
  deterministic evaluation of the agent logic without a database.
* PgIndex: pgvector HNSW search in PostgreSQL. Every query is filtered by policy, claim (or
  policy-wide), document type, embedding model and the quarantine flag before ranking.

Both return plain dicts. The verifier re-fetches by (doc_id, section, page), so a locator must
point at something that really exists.
"""

from __future__ import annotations

from typing import Any, Protocol

from app.ingestion.pipeline import ChunkRecord, to_pgvector


class Index(Protocol):
    def search(self, *, claim_id: str, policy_id: str, doc_types: list[str], query: str, k: int) -> list[dict[str, Any]]: ...

    def fetch(self, doc_id: str, section: str, page: int) -> dict[str, Any] | None: ...


def _visible(record: ChunkRecord, claim_id: str, policy_id: str) -> bool:
    if record.policy_id != policy_id:
        return False
    return record.claim_id is None or record.claim_id == claim_id


class MemoryIndex:
    def __init__(self, records: list[ChunkRecord], titles: dict[str, str], embedder, model_id: str):
        self.records = records
        self.titles = titles
        self.embedder = embedder
        self.model_id = model_id
        self._vectors = {
            i: v for i, v in zip(
                [i for i, r in enumerate(records) if not r.quarantined],
                embedder.embed_documents([r.content for r in records if not r.quarantined]),
            )
        }

    def search(self, *, claim_id, policy_id, doc_types, query, k):
        query_vector = self.embedder.embed_query(query)
        hits = []
        for i, record in enumerate(self.records):
            if record.quarantined or record.doc_type not in doc_types or not _visible(record, claim_id, policy_id):
                continue
            score = sum(a * b for a, b in zip(query_vector, self._vectors[i]))
            hits.append((score, record))
        hits.sort(key=lambda pair: (-pair[0], pair[1].doc_id, pair[1].chunk_index))
        return [
            {
                "doc_id": r.doc_id, "title": self.titles.get(r.doc_id, r.doc_id), "section": r.section,
                "page": r.page, "content": r.content, "source_version": r.source_version,
                "doc_type": r.doc_type, "access_scope": r.access_scope, "claim_id": r.claim_id,
                "policy_id": r.policy_id, "score": round(float(s), 4),
            }
            for s, r in hits[:k]
        ]

    def count_quarantined(self, claim_id, policy_id):
        return sum(1 for r in self.records if r.quarantined and _visible(r, claim_id, policy_id))

    def fetch(self, doc_id, section, page):
        pieces = [r for r in self.records if r.doc_id == doc_id and r.section == section and r.page == page]
        if not pieces:
            return None
        first = pieces[0]
        return {
            "doc_id": doc_id, "content": " ".join(p.content for p in sorted(pieces, key=lambda p: p.chunk_index)),
            "quarantined": any(p.quarantined for p in pieces), "source_version": first.source_version,
            "doc_type": first.doc_type, "access_scope": first.access_scope, "claim_id": first.claim_id,
            "policy_id": first.policy_id, "title": self.titles.get(doc_id, doc_id),
        }


class PgIndex:
    def __init__(self, pool, embedder, model_id: str):
        self.pool = pool
        self.embedder = embedder
        self.model_id = model_id

    def search(self, *, claim_id, policy_id, doc_types, query, k):
        vector = to_pgvector(self.embedder.embed_query(query))
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT c.doc_id, d.title, c.section, c.page, c.content, c.source_version, c.doc_type,
                          c.access_scope, c.claim_id, c.policy_id, 1 - (c.embedding <=> %s::vector) AS score
                   FROM claims.chunks c JOIN claims.documents d ON d.doc_id = c.doc_id
                   WHERE c.policy_id = %s AND (c.claim_id IS NULL OR c.claim_id = %s)
                     AND c.doc_type = ANY(%s) AND NOT c.quarantined AND c.embedding_model = %s
                   ORDER BY c.embedding <=> %s::vector, c.doc_id, c.chunk_index
                   LIMIT %s""",
                (vector, policy_id, claim_id, list(doc_types), self.model_id, vector, k),
            ).fetchall()
        for row in rows:
            row["score"] = round(float(row["score"]), 4)
        return rows

    def count_quarantined(self, claim_id, policy_id):
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT count(*) AS n FROM claims.chunks WHERE quarantined AND policy_id = %s AND (claim_id IS NULL OR claim_id = %s)",
                (policy_id, claim_id),
            ).fetchone()
        return int(row["n"])

    def fetch(self, doc_id, section, page):
        with self.pool.connection() as conn:
            row = conn.execute(
                """SELECT c.doc_id, string_agg(c.content, ' ' ORDER BY c.chunk_index) AS content,
                          bool_or(c.quarantined) AS quarantined, d.source_version, d.doc_type, d.access_scope,
                          d.claim_id, d.policy_id, d.title
                   FROM claims.chunks c JOIN claims.documents d ON d.doc_id = c.doc_id
                   WHERE c.doc_id = %s AND c.section = %s AND c.page = %s
                   GROUP BY c.doc_id, d.source_version, d.doc_type, d.access_scope, d.claim_id, d.policy_id, d.title""",
                (doc_id, section, page),
            ).fetchone()
        return row
