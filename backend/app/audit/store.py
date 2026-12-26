"""Append-only audit trail. The database trigger in db/schema.sql rejects UPDATE and DELETE.

Audit rows never contain claim narratives, claimant identifiers or document text. The question
is stored as a SHA-256 so two runs can be compared without storing the text.
"""

from __future__ import annotations

import hashlib

from psycopg.types.json import Jsonb


class AuditStore:
    def __init__(self, pool):
        self.pool = pool

    def record(
        self,
        *,
        request_id: str,
        service_identity: str,
        resource: str,
        action: str,
        decision: str,
        subject_id: str | None = None,
        run_id: str | None = None,
        agent_id: str | None = None,
        tool: str | None = None,
        reason_code: str | None = None,
        question: str | None = None,
        detail: dict | None = None,
    ) -> None:
        question_hash = hashlib.sha256(question.encode("utf-8")).hexdigest() if question else None
        with self.pool.connection() as conn:
            conn.execute(
                """INSERT INTO audit.events
                   (request_id, run_id, subject_id, service_identity, agent_id, tool, resource, action,
                    decision, reason_code, question_sha256, detail)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    request_id, run_id, subject_id, service_identity, agent_id, tool, resource, action,
                    decision, reason_code, question_hash, Jsonb(detail or {}),
                ),
            )

    def list_events(self, limit: int = 100) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT * FROM audit.events ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
        for row in rows:
            row["event_time"] = row["event_time"].isoformat()
        return rows
