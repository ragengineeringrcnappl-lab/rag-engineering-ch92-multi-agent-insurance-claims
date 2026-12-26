"""Shared state (blackboard) for one investigation run.

Rules enforced here, not by convention:
* Schema validation: every payload is validated against its kind's model before it is stored.
* Append-only: evidence ids are never overwritten, and verification or merge records are new events.
* No impersonation: an agent may only write evidence and findings under its own agent id.
* Cancellation and sealing: after a cancel or after the run is sealed, no agent write is accepted.
Every accepted event is also written to runs.state_events, which has an append-only trigger.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from app.models import AgentResult, Conflict, EvidenceObject, Finding, TOOL_SCHEMA_VERSION
from app.orchestration.context import RunCancelled
from app.security.redaction import redact


class VerificationRecord(BaseModel):
    evidence_id: str
    status: Literal["verified", "rejected"]
    reason: str | None = None


class MergeRecord(BaseModel):
    canonical_id: str
    duplicate_ids: list[str] = Field(min_length=1)
    rule: str


class LimitationRecord(BaseModel):
    text: str = Field(min_length=1, max_length=300)


class LateWriteRejected(Exception):
    """A write arrived after the run was sealed."""


class SchemaRejected(Exception):
    """A payload did not validate against its kind's model."""


KIND_MODELS: dict[str, type[BaseModel]] = {
    "evidence": EvidenceObject,
    "verification": VerificationRecord,
    "merge": MergeRecord,
    "finding": Finding,
    "conflict": Conflict,
    "limitation": LimitationRecord,
    "task_result": AgentResult,
}
SYSTEM_KINDS = {"task_result", "tool_denied", "sealed"}


class MemorySink:
    def __init__(self):
        self.rows: list[dict[str, Any]] = []

    def write(self, run_id: str, seq: int, agent_id: str, kind: str, payload: dict, schema_version: str) -> None:
        self.rows.append({"run_id": run_id, "seq": seq, "agent_id": agent_id, "kind": kind, "payload": payload,
                          "schema_version": schema_version})


class PgSink:
    """Persists events to runs.state_events (append-only table)."""

    def __init__(self, pool):
        self.pool = pool

    def write(self, run_id: str, seq: int, agent_id: str, kind: str, payload: dict, schema_version: str) -> None:
        from psycopg.types.json import Jsonb

        with self.pool.connection() as conn:
            conn.execute(
                """INSERT INTO runs.state_events (run_id, seq, agent_id, kind, payload, schema_version)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (run_id, seq, agent_id, kind, Jsonb(payload), schema_version),
            )


class SharedState:
    def __init__(self, run_id: str, guard: Callable[[], bool], sink=None, clock: Callable[[], float] = time.time):
        self.run_id = run_id
        self._guard = guard          # returns True when the run is cancelled
        self._sink = sink
        self._clock = clock
        self._events: list[dict[str, Any]] = []
        self._evidence: dict[str, EvidenceObject] = {}
        self.sealed = False

    # ----- writes ---------------------------------------------------------
    def append(self, agent_id: str, kind: str, payload: dict) -> int:
        if self._guard():
            raise RunCancelled()
        if self.sealed:
            raise LateWriteRejected(f"run {self.run_id} is sealed")
        if kind == "tool_denied":
            return self._store(agent_id, kind, payload)
        if kind in SYSTEM_KINDS or kind not in KIND_MODELS:
            raise SchemaRejected(f"kind {kind!r} is not writable by agents")

        model = KIND_MODELS[kind]
        try:
            record = model.model_validate(payload)
        except ValueError as exc:
            raise SchemaRejected(f"{kind} failed validation: {exc.__class__.__name__}") from exc

        if kind == "evidence":
            if record.agent_id != agent_id:
                raise SchemaRejected("an agent may only write evidence under its own agent id")
            if record.evidence_id in self._evidence:
                raise SchemaRejected("evidence ids are append-only and cannot be overwritten")
            record.quoted_text = redact(record.quoted_text)
            self._evidence[record.evidence_id] = record
            return self._store(agent_id, kind, record.model_dump())
        if kind == "finding" and record.evidence_ids and any(e not in self._evidence for e in record.evidence_ids):
            raise SchemaRejected("finding cites evidence that is not in shared state")
        return self._store(agent_id, kind, record.model_dump())

    def record_system(self, kind: str, payload: dict) -> int:
        """System records (task results, sealing) are written even after cancellation: they are status, not evidence."""
        if self.sealed and kind != "sealed":
            raise LateWriteRejected(f"run {self.run_id} is sealed")
        model = KIND_MODELS.get(kind)
        if model is not None:
            payload = model.model_validate(payload).model_dump(mode="json")
        return self._store("system", kind, payload)

    def seal(self) -> None:
        self._store("system", "sealed", {"at": self._clock()})
        self.sealed = True

    def _store(self, agent_id: str, kind: str, payload: dict) -> int:
        seq = len(self._events) + 1
        payload = json.loads(json.dumps(payload, default=str))
        self._events.append({"seq": seq, "agent_id": agent_id, "kind": kind, "payload": payload,
                             "at": self._clock()})
        if self._sink is not None:
            self._sink.write(self.run_id, seq, agent_id, kind, payload, TOOL_SCHEMA_VERSION)
        return seq

    # ----- reads ----------------------------------------------------------
    def events(self) -> list[dict[str, Any]]:
        return list(self._events)

    def evidence(self) -> list[EvidenceObject]:
        return list(self._evidence.values())

    def get_evidence(self, evidence_id: str) -> EvidenceObject | None:
        return self._evidence.get(evidence_id)

    def verification_status(self, evidence_id: str) -> str | None:
        status = None
        for event in self._events:
            if event["kind"] == "verification" and event["payload"]["evidence_id"] == evidence_id:
                status = event["payload"]["status"]
        return status

    def merged_duplicates(self) -> set[str]:
        out: set[str] = set()
        for event in self._events:
            if event["kind"] == "merge":
                out.update(event["payload"]["duplicate_ids"])
        return out

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [e["payload"] for e in self._events if e["kind"] == kind]

    def snapshot(self) -> dict[str, Any]:
        return {
            "evidence": [e.model_dump(mode="json") for e in self._evidence.values()],
            "verification": {eid: self.verification_status(eid) for eid in self._evidence},
            "merged_duplicates": sorted(self.merged_duplicates()),
            "findings": self.of_kind("finding"),
            "conflicts": self.of_kind("conflict"),
            "limitations": self.of_kind("limitation"),
            "tasks": self.of_kind("task_result"),
        }
