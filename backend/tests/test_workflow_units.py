import pytest

from app.baselines.deterministic import verdict_for
from app.models import TaskStatus
from app.evaluation.cases import load_cases
from tests.helpers import CLAIMS, CancelAfter, FakeClock, investigate, make_index

EXPECTED = {c["claim_id"]: c["expected_verdict"] for c in load_cases()["cases"] if c["case_id"] in
            {"EV-01", "EV-03", "EV-04", "EV-05", "EV-06", "EV-07", "EV-09"}}


@pytest.mark.parametrize("claim_id,verdict", sorted(EXPECTED.items()))
def test_multi_agent_reaches_the_expected_verdict(claim_id, verdict):
    result, _ = investigate(claim_id)
    assert result.status.value == "completed"
    assert result.verdict == verdict


def test_every_published_finding_cites_verified_evidence():
    result, _ = investigate("CLM-2601")
    verified = {e.evidence_id for e in result.evidence}
    statuses = {t.agent_type: t.status for t in result.tasks}
    assert statuses["verifier"] == TaskStatus.succeeded
    for finding in result.findings:
        assert finding.evidence_ids and set(finding.evidence_ids) <= verified
        assert not finding.unverified


def test_full_trace_contains_each_kind_of_shared_state_event():
    result, sink = investigate("CLM-2603")
    kinds = {row["kind"] for row in sink.rows}
    assert {"evidence", "verification", "finding", "task_result", "sealed"} <= kinds
    assert sink.rows[-1]["kind"] == "sealed"


def test_injected_instructions_in_photo_log_never_reach_evidence():
    result, _ = investigate("CLM-2603")
    assert result.metrics.quarantined_chunks == 1
    assert all("ignore previous" not in e.quoted_text.lower() for e in result.evidence)
    assert result.verdict == "covered"


def test_redacted_identifiers_never_appear_in_evidence_or_findings():
    result, _ = investigate("CLM-2606")
    text = " ".join(e.quoted_text for e in result.evidence) + " ".join(f.statement for f in result.findings)
    assert "123-45-6789" not in text and "[REDACTED-SSN]" in text


def test_verifier_ablation_publishes_unverified_findings_and_says_so():
    result, _ = investigate("CLM-2601", ablate=["verifier"])
    assert result.verdict == "covered"
    assert all(f.unverified for f in result.findings)
    assert [t.status for t in result.tasks if t.agent_type == "verifier"] == [TaskStatus.skipped]


def test_endorsement_ablation_changes_the_sewer_verdict():
    with_endorsement, _ = investigate("CLM-2603")
    without, _ = investigate("CLM-2603", ablate=["endorsement"])
    assert with_endorsement.verdict == "covered"
    assert without.verdict == "excluded"


def test_single_agent_baseline_misses_the_contradiction_and_the_boundary():
    contradictory, _ = investigate("CLM-2604", mode="single_agent")
    boundary, _ = investigate("CLM-2501", mode="single_agent")
    assert contradictory.verdict == "covered" and not contradictory.conflicts
    assert boundary.verdict == "covered"
    assert all(f.unverified for f in contradictory.findings)


def test_deterministic_baseline_has_no_evidence_behind_its_verdict():
    result, sink = investigate("CLM-2602", mode="deterministic")
    assert result.verdict == "excluded" and result.evidence == [] and sink.rows == []
    assert verdict_for(CLAIMS["CLM-2601"])[0] == "covered"


def test_run_budget_exhaustion_stops_the_run_with_a_reason():
    result, _ = investigate("CLM-2601", budget_cost=0.006)
    assert result.status.value == "budget_exhausted"
    assert result.verdict == "insufficient_evidence"


def test_deadline_stops_the_run_and_no_verdict_is_published():
    result, _ = investigate("CLM-2601", clock=FakeClock(step=2.0), deadline_seconds=5)
    assert result.status.value in ("deadline_exceeded", "failed")
    assert result.verdict == "insufficient_evidence"


def test_transient_fault_on_a_critical_specialist_recovers_within_retry_budget():
    result, _ = investigate("CLM-2601", faults={"policy_clause": 1})
    task = next(t for t in result.tasks if t.agent_type == "policy_clause")
    assert task.status == TaskStatus.succeeded and task.attempts == 2
    assert result.verdict == "covered" and result.metrics.retries == 1


def test_permanent_failure_of_a_critical_specialist_stops_the_run():
    result, _ = investigate("CLM-2601", faults={"policy_clause": 10})
    assert result.status.value == "failed"
    assert result.stop_reason == "dependency_failed"
    assert result.verdict == "insufficient_evidence"
    assert not any(t.agent_type == "supervisor" for t in result.tasks)


def test_non_critical_failure_is_recorded_as_a_limitation_and_the_run_completes():
    result, _ = investigate("CLM-2601", faults={"chronology": 10})
    task = next(t for t in result.tasks if t.agent_type == "chronology")
    assert task.status == TaskStatus.failed
    assert result.status.value == "completed" and result.verdict == "covered"


def test_cancellation_mid_run_stops_work_and_seals_without_late_evidence():
    cancel = CancelAfter(calls=12)
    result, sink = investigate("CLM-2601", is_cancelled=cancel)
    assert result.status.value == "cancelled"
    assert result.verdict == "insufficient_evidence"
    kinds = [row["kind"] for row in sink.rows]
    last_cancelled = max((i for i, row in enumerate(sink.rows)
                          if row["kind"] == "task_result" and row["payload"]["status"] == "cancelled"), default=None)
    assert last_cancelled is not None
    assert "evidence" not in kinds[last_cancelled:]
    assert kinds[-1] == "sealed"


def test_every_claim_has_a_planned_trace_with_task_results_for_each_agent():
    result, _ = investigate("CLM-2605")
    agents = [t.agent_type for t in result.tasks]
    assert agents[0] == "planner" and agents[-1] == "supervisor"
    assert all(t.status in (TaskStatus.succeeded, TaskStatus.skipped) for t in result.tasks)
