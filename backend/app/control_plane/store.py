"""Control-plane operations on runs, reviews and approvals. Writes are small and transactional."""

from __future__ import annotations

import time

from psycopg.types.json import Jsonb

from app.security.signing import sign_record

APPROVAL_KEY_ENV = "DECISION_SIGNING_KEY"


def list_runs(pool, identity: dict, limit: int) -> list[dict]:
    sql = ("SELECT run_id, claim_id, requested_by, mode, status, stop_reason, total_cost, duration_ms, "
           "created_at, finished_at, cancel_requested FROM runs.investigation_runs ")
    params: list = []
    if "claims_analyst" in identity["roles"] and not {"claims_professional", "compliance_auditor", "platform_operator"} & set(identity["roles"]):
        sql += "WHERE requested_by = %s "
        params.append(identity["sub"])
    sql += "ORDER BY created_at DESC LIMIT %s"
    params.append(limit)
    with pool.connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_iso(r) for r in rows]


def get_run(pool, run_id: str) -> dict | None:
    with pool.connection() as conn:
        row = conn.execute(
            """SELECT run_id, claim_id, requested_by, mode, status, stop_reason, total_cost, duration_ms, created_at,
                      finished_at, cancel_requested, config, result FROM runs.investigation_runs WHERE run_id = %s""",
            (run_id,),
        ).fetchone()
    return _iso(row) if row else None


def trace(pool, run_id: str) -> dict:
    with pool.connection() as conn:
        events = conn.execute(
            """SELECT seq, agent_id, kind, payload, schema_version, event_time FROM runs.state_events
               WHERE run_id = %s ORDER BY seq""",
            (run_id,),
        ).fetchall()
    for e in events:
        e["event_time"] = e["event_time"].isoformat()
    return {"run_id": run_id, "events": events}


def request_cancel(pool, run_id: str) -> dict | None:
    with pool.connection() as conn:
        row = conn.execute(
            """UPDATE runs.investigation_runs SET cancel_requested = true
               WHERE run_id = %s AND status = 'running' RETURNING run_id, status, cancel_requested""",
            (run_id,),
        ).fetchone()
        if row is None:
            row = conn.execute("SELECT run_id, status, cancel_requested FROM runs.investigation_runs WHERE run_id = %s",
                               (run_id,)).fetchone()
    return row


def list_reviews(pool, status: str | None) -> list[dict]:
    sql = """SELECT r.run_id, r.claim_id, r.status, r.created_at, r.decided_at, i.requested_by, i.stop_reason,
                    i.result->>'verdict' AS verdict, i.result->>'summary' AS summary
             FROM runs.reviews r JOIN runs.investigation_runs i ON i.run_id = r.run_id"""
    params: list = []
    if status:
        sql += " WHERE r.status = %s"
        params.append(status)
    sql += " ORDER BY r.created_at DESC"
    with pool.connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_iso(r) for r in rows]


def decide_review(pool, run_id: str, reviewer: str, decision: str, note: str, key: str) -> dict | None:
    """Record a signed approval. Separation of duties: the analyst who ran the investigation cannot decide it."""
    with pool.connection() as conn, conn.transaction():
        run = conn.execute("SELECT requested_by, status FROM runs.investigation_runs WHERE run_id = %s", (run_id,)).fetchone()
        if run is None:
            return None
        review = conn.execute("SELECT status FROM runs.reviews WHERE run_id = %s FOR UPDATE", (run_id,)).fetchone()
        if review is None:
            return None
        record = {"run_id": run_id, "reviewer_id": reviewer, "decision": decision, "note": note, "decided_at": time.time()}
        signature = sign_record(record, key)
        conn.execute(
            """INSERT INTO runs.approvals (run_id, reviewer_id, decision, note, signature, record)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (run_id, reviewer, decision, note, signature, Jsonb(record)),
        )
        conn.execute("UPDATE runs.reviews SET status = %s, decided_at = now() WHERE run_id = %s", (decision, run_id))
    return {"run_id": run_id, "decision": decision, "reviewer_id": reviewer, "signature": signature,
            "requested_by": run["requested_by"]}


def get_approvals(pool, run_id: str) -> list[dict]:
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT approval_id, reviewer_id, decision, note, signature, created_at FROM runs.approvals WHERE run_id = %s ORDER BY approval_id",
            (run_id,),
        ).fetchall()
    return [_iso(r) for r in rows]


def _iso(row: dict) -> dict:
    for key, value in list(row.items()):
        if hasattr(value, "isoformat"):
            row[key] = value.isoformat()
        elif key == "total_cost" and value is not None:
            row[key] = float(value)
    return row
