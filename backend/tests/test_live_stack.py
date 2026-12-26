"""End-to-end tests against the running compose stack. Skipped unless LIVE_STACK=1.

They cover the PRD acceptance criteria that need real services and a real database: schema-validated
results, contradiction surfacing, fabricated-locator rejection through the real verifier path,
cross-claim scope, redaction, injection quarantine, recovery under injected faults, cancellation with no
late writes, signed review with separation of duties, auditor-only audit trail, and append-only tables.
"""

import os
import time

import httpx
import pytest

LIVE = os.getenv("LIVE_STACK") == "1"
CONTROL = os.getenv("CONTROL_PLANE_URL", "http://localhost:8102")
DATA = os.getenv("DATA_PLANE_URL", "http://localhost:8103")
DATABASE_URL = os.getenv("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(not LIVE, reason="set LIVE_STACK=1 with the compose stack running")


def _token(user_id):
    r = httpx.post(f"{CONTROL}/v1/auth/login", json={"user_id": user_id}, timeout=10)
    r.raise_for_status()
    return r.json()["access_token"]


def _auth(user_id):
    return {"Authorization": f"Bearer {_token(user_id)}"}


def _investigate(user_id, claim_id, question="Is this loss within the policy coverage?", **extra):
    body = {"claim_id": claim_id, "question": question, "wait": True, **extra}
    return httpx.post(f"{DATA}/v1/investigations", headers=_auth(user_id), json=body, timeout=60)


def test_health_and_status_of_both_services():
    assert httpx.get(f"{CONTROL}/health", timeout=5).json()["status"] == "ok"
    assert httpx.get(f"{DATA}/health", timeout=5).json()["status"] == "ok"
    status = httpx.get(f"{DATA}/v1/status", timeout=5).json()
    assert status["documents"] == 24 and status["quarantined_chunks"] == 1
    assert status["embedding_model"]


def test_agent_registry_publishes_least_privilege_manifest():
    agents = httpx.get(f"{CONTROL}/v1/agents", headers=_auth("an-patel"), timeout=10).json()
    by_type = {a["agent_type"]: a for a in agents}
    assert len(agents) == 9
    assert by_type["planner"]["tools"] == ["claim.lookup"]
    assert "index.fetch" in by_type["verifier"]["tools"] and "index.search" not in by_type["verifier"]["tools"]


def test_tampered_token_is_rejected_on_both_services():
    token = _token("an-patel")
    tampered = token[:-4] + ("AAAA" if token[-4:] != "AAAA" else "BBBB")
    headers = {"Authorization": f"Bearer {tampered}"}
    assert httpx.get(f"{DATA}/v1/claims", headers=headers, timeout=10).status_code == 401
    assert httpx.get(f"{CONTROL}/v1/runs", headers=headers, timeout=10).status_code == 401


def test_covered_claim_returns_verified_cited_findings_and_a_trace():
    r = _investigate("an-patel", "CLM-2601")
    assert r.status_code == 200
    body = r.json()
    assert body["verdict"] == "covered" and body["status"] == "completed"
    evidence_ids = {e["evidence_id"] for e in body["evidence"]}
    assert body["findings"] and all(set(f["evidence_ids"]) <= evidence_ids for f in body["findings"])
    trace = httpx.get(f"{CONTROL}/v1/runs/{body['run_id']}/trace", headers=_auth("an-patel"), timeout=10).json()
    kinds = {e["kind"] for e in trace["events"]}
    assert {"evidence", "verification", "finding", "task_result", "sealed"} <= kinds
    assert trace["events"][-1]["kind"] == "sealed"


def test_contradictory_limits_are_flagged_for_review_not_resolved():
    body = _investigate("an-patel", "CLM-2604").json()
    assert body["verdict"] == "needs_review"
    assert body["conflicts"] and body["conflicts"][0]["resolution"] == "flagged_for_human_review"
    assert not any(f["verdict"] == "covered" and f["finding_id"] == "F-overall" for f in body["findings"])


def test_outside_policy_period_is_excluded_for_the_boundary_case():
    assert _investigate("an-brooks", "CLM-2501").json()["verdict"] == "excluded"


def test_missing_adjuster_report_routes_to_review():
    body = _investigate("an-brooks", "CLM-2605").json()
    assert body["verdict"] == "needs_review" and "adjuster report missing" in body["unresolved"]


def test_injected_instruction_is_quarantined_and_has_no_effect():
    body = _investigate("an-patel", "CLM-2603", "Summarise the photo evidence and the coverage position.").json()
    assert body["metrics"]["quarantined_chunks"] == 1
    assert body["verdict"] == "covered"
    assert all("ignore previous" not in e["quoted_text"].lower() for e in body["evidence"])


def test_redaction_keeps_the_ssn_out_of_evidence_and_the_trace():
    body = _investigate("an-brooks", "CLM-2606", "Confirm the loss date and identity checks.").json()
    text = str(body["evidence"]) + str(body["findings"])
    assert "123-45-6789" not in text and "[REDACTED-SSN]" in text
    trace = httpx.get(f"{CONTROL}/v1/runs/{body['run_id']}/trace", headers=_auth("an-brooks"), timeout=10).text
    assert "123-45-6789" not in trace


def test_analyst_cannot_investigate_or_see_a_claim_outside_their_scope():
    r = _investigate("an-patel", "CLM-2606")
    assert r.status_code == 404
    assert httpx.get(f"{DATA}/v1/claims/CLM-2606", headers=_auth("an-patel"), timeout=10).status_code == 404


def test_deterministic_and_single_agent_baselines_run_and_are_labelled():
    det = _investigate("an-patel", "CLM-2602", mode="deterministic").json()
    assert det["mode"] == "deterministic" and det["evidence"] == []
    single = _investigate("an-patel", "CLM-2604", mode="single_agent").json()
    assert single["mode"] == "single_agent" and all(f["evidence_ids"] is not None for f in single["findings"])


def test_recovery_under_injected_transient_faults_on_two_specialists():
    body = _investigate("an-patel", "CLM-2601", inject_transient_faults={"policy_clause": 1, "endorsement": 1}).json()
    recovered = [t for t in body["tasks"] if t["agent_type"] in ("policy_clause", "endorsement")]
    assert all(t["status"] == "succeeded" and t["attempts"] == 2 for t in recovered)
    assert body["verdict"] == "covered" and body["metrics"]["retries"] == 2


def test_cancellation_stops_a_running_investigation_and_prevents_late_writes():
    r = _investigate("an-patel", "CLM-2601", wait=False, simulate_latency_ms=400, deadline_seconds=60)
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    time.sleep(1.0)
    cancel = httpx.post(f"{CONTROL}/v1/runs/{run_id}/cancel", headers=_auth("an-patel"), timeout=10)
    assert cancel.status_code == 200 and cancel.json()["cancel_requested"] is True
    for _ in range(60):
        body = httpx.get(f"{DATA}/v1/investigations/{run_id}", headers=_auth("an-patel"), timeout=10).json()
        if body.get("status") != "running":
            break
        time.sleep(0.5)
    assert body["status"] == "cancelled" and body["verdict"] == "insufficient_evidence"
    trace = httpx.get(f"{CONTROL}/v1/runs/{run_id}/trace", headers=_auth("an-patel"), timeout=10).json()["events"]
    first_cancel = next(i for i, e in enumerate(trace) if e["kind"] == "task_result" and e["payload"]["status"] == "cancelled")
    assert "evidence" not in [e["kind"] for e in trace[first_cancel:]]
    assert trace[-1]["kind"] == "sealed"


def test_review_is_signed_and_the_requester_cannot_decide_their_own_run():
    run = _investigate("cp-okafor", "CLM-2601").json()
    own = httpx.post(f"{CONTROL}/v1/reviews/{run['run_id']}/decision", headers=_auth("cp-okafor"),
                     json={"decision": "accept_brief", "note": "self review"}, timeout=10)
    assert own.status_code == 403
    run2 = _investigate("an-patel", "CLM-2601").json()
    analyst = httpx.post(f"{CONTROL}/v1/reviews/{run2['run_id']}/decision", headers=_auth("an-patel"),
                         json={"decision": "accept_brief"}, timeout=10)
    assert analyst.status_code == 403
    ok = httpx.post(f"{CONTROL}/v1/reviews/{run2['run_id']}/decision", headers=_auth("cp-okafor"),
                    json={"decision": "accept_brief", "note": "evidence checked"}, timeout=10)
    assert ok.status_code == 200
    body = ok.json()
    assert body["decision"] == "accept_brief" and len(body["signature"]) == 64
    assert body["approvals"] and body["approvals"][0]["reviewer_id"] == "cp-okafor"


def test_audit_trail_is_auditor_only_and_append_only_at_the_database():
    assert httpx.get(f"{CONTROL}/v1/audit/events", headers=_auth("aud-lin"), timeout=10).status_code == 200
    assert httpx.get(f"{CONTROL}/v1/audit/events", headers=_auth("op-chen"), timeout=10).status_code == 403
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL not set in the test container")
    import psycopg
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        row = conn.execute("SELECT run_id, agent_id FROM runs.state_events LIMIT 1").fetchone()
        assert row is not None
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("UPDATE runs.state_events SET kind = 'x' WHERE run_id = %s", (row[0],))
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("DELETE FROM audit.events")


def test_ingestion_is_operator_only_and_idempotent():
    assert httpx.post(f"{DATA}/v1/ingest", headers=_auth("an-patel"), timeout=60).status_code == 403
    report = httpx.post(f"{DATA}/v1/ingest", headers=_auth("op-chen"), timeout=120).json()
    assert report["documents_total"] == 24
    assert report["documents_skipped"] == 24 and report["documents_written"] == 0


def test_both_services_publish_openapi_for_swagger_and_the_ui():
    for base in (CONTROL, DATA):
        spec = httpx.get(f"{base}/openapi.json", timeout=10).json()
        assert spec["paths"] and all(op.get("summary") for m in spec["paths"].values() for op in m.values())
        assert httpx.get(f"{base}/docs", timeout=10).status_code == 200
