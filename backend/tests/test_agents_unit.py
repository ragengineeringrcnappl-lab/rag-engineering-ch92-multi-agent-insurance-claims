from app.agents.conflict_detector_agent import detect
from app.agents.supervisor_agent import decide
from app.agents.verifier_agent import find_duplicate_groups, verify_one
from app.agents.toolkit import evidence_id
from app.models import Conflict, EvidenceObject, Locator
from tests.helpers import CLAIMS, make_index

CLAIM = CLAIMS["CLM-2601"]


def _ev(eid, facts, source="HO-FORM-POL-HO-1001", section="I.A Coverage", page=3, quote="x y", agent="policy_clause",
        doc_type="policy_form", scope="policy_docs"):
    return {"evidence_id": eid, "source_id": source, "facts": facts, "quoted_text": quote,
            "locator": {"section": section, "page": page}, "doc_type": doc_type, "access_scope": scope,
            "agent_id": f"agent:{agent}", "source_version": "HO3-2024.2", "claim_id": "CLM-2601"}


def _chunk(**kw):
    base = {"content": "Sudden and accidental discharge of water from plumbing is covered up to $25,000.",
            "quarantined": False, "policy_id": "POL-HO-1001", "claim_id": None, "access_scope": "policy_docs",
            "source_version": "HO3-2024.2"}
    base.update(kw)
    return base


# ----- verifier ---------------------------------------------------------------
def test_verifier_accepts_a_real_locator_and_quote():
    ev = EvidenceObject(**{**_ev("e1", {}), "claim_id": "CLM-2601", "evidence_id": "e1",
                           "quoted_text": "Sudden and accidental discharge of water from plumbing is covered up to $25,000.",
                           "extraction_method": "clause_rule", "confidence": 0.9, "agent_id": "agent:policy_clause",
                           "locator": Locator(section="I.A Coverage", page=3)})
    assert verify_one(ev, _chunk(), "CLM-2601", "POL-HO-1001") is None


def test_verifier_rejects_fabricated_locator_quarantined_and_cross_claim_sources():
    ev = EvidenceObject(**{**_ev("e1", {}), "claim_id": "CLM-2601", "extraction_method": "clause_rule",
                           "confidence": 0.9, "agent_id": "agent:policy_clause",
                           "quoted_text": "Sudden and accidental discharge of water from plumbing is covered.",
                           "locator": Locator(section="I.A Coverage", page=3)})
    assert verify_one(ev, None, "CLM-2601", "POL-HO-1001") == "fabricated_locator"
    assert verify_one(ev, _chunk(quarantined=True), "CLM-2601", "POL-HO-1001") == "quarantined_source"
    assert verify_one(ev, _chunk(claim_id="CLM-2606"), "CLM-2601", "POL-HO-1001") == "inaccessible_source"
    assert verify_one(ev, _chunk(policy_id="POL-HO-1002"), "CLM-2601", "POL-HO-1001") == "inaccessible_source"
    assert verify_one(ev, _chunk(access_scope="claim_docs"), "CLM-2601", "POL-HO-1001") == "access_scope_mismatch"
    assert verify_one(ev, _chunk(source_version="HO3-2025.1"), "CLM-2601", "POL-HO-1001") == "version_mismatch"


def test_verifier_rejects_a_quote_that_is_not_in_the_source():
    ev = EvidenceObject(evidence_id="e2", claim_id="CLM-2601", source_id="HO-FORM-POL-HO-1001",
                        source_version="HO3-2024.2", locator=Locator(section="I.A Coverage", page=3),
                        quoted_text="Flood damage is covered in full without limit.", extraction_method="clause_rule",
                        confidence=0.9, access_scope="policy_docs", agent_id="agent:policy_clause")
    assert verify_one(ev, _chunk(), "CLM-2601", "POL-HO-1001") == "quote_not_in_source"


def test_redacted_quotes_still_verify_against_redacted_sources():
    chunk = _chunk(content="Claimant SSN 123-45-6789 on file. Loss date 2026-08-08 confirmed.")
    ev = EvidenceObject(evidence_id="e3", claim_id="CLM-2601", source_id="CORR-2606", source_version="HO3-2024.2",
                        locator=Locator(section="Identity", page=1),
                        quoted_text="Claimant SSN 123-45-6789 on file. Loss date 2026-08-08 confirmed.",
                        extraction_method="date_rule", confidence=0.9, access_scope="policy_docs", agent_id="agent:chronology")
    from app.security.redaction import redact
    ev.quoted_text = redact(ev.quoted_text)
    assert verify_one(ev, chunk, "CLM-2601", "POL-HO-1001") is None


def test_duplicate_groups_keep_provenance_and_are_detected_by_locator_and_quote():
    a = EvidenceObject(**{**_ev("a", {}), "claim_id": "CLM-2601", "extraction_method": "clause_rule", "confidence": 0.9,
                          "agent_id": "agent:policy_clause", "locator": Locator(section="I.A Coverage", page=3),
                          "quoted_text": "Sudden accidental discharge of water."})
    b = a.model_copy(update={"evidence_id": "b", "agent_id": "agent:document_examiner", "quoted_text": "Sudden  accidental discharge of WATER."})
    c = a.model_copy(update={"evidence_id": "c", "locator": Locator(section="I.B Exclusions", page=4)})
    groups = find_duplicate_groups([a, b, c])
    assert len(groups) == 1 and [e.evidence_id for e in groups[0]] == ["a", "b"]


def test_evidence_ids_are_stable_per_agent_and_sentence():
    assert evidence_id("agent:policy_clause", "d", "s", 1, "x") == evidence_id("agent:policy_clause", "d", "s", 1, "x")
    assert evidence_id("agent:policy_clause", "d", "s", 1, "x") != evidence_id("agent:endorsement", "d", "s", 1, "x")


# ----- conflicts ------------------------------------------------------------
def test_conflicting_limits_from_two_sources_are_surfaced_not_resolved():
    verified = [
        {"evidence_id": "p", "source_id": "HO-FORM-POL-HO-1002", "facts": {"clause": "grant", "peril": "water_discharge", "limit": 25000}},
        {"evidence_id": "e", "source_id": "END-PPL-07-POL-HO-1002", "facts": {"clause": "limit_change", "peril": "water_discharge", "limit": 15000}},
    ]
    conflicts = detect(CLAIMS["CLM-2601"] | {"loss_type": "water_discharge"}, verified)
    assert [c.topic for c in conflicts] == ["limit"]
    assert conflicts[0].resolution == "flagged_for_human_review"


def test_no_conflict_for_a_single_consistent_source_and_date_mismatch_is_flagged():
    verified = [{"evidence_id": "p", "source_id": "HO-FORM-POL-HO-1001", "facts": {"clause": "grant", "peril": "water_discharge", "limit": 25000}},
                {"evidence_id": "d", "source_id": "ADJ-2601", "facts": {"topic": "date", "event": "loss", "date": "2026-03-15"}}]
    conflicts = detect(CLAIM, verified)
    assert [c.topic for c in conflicts] == ["date"]


# ----- supervisor decision rules -------------------------------------------
def test_decide_covered_with_limit_and_cited_grant():
    d = decide(CLAIM, [_ev("g", {"clause": "grant", "peril": "water_discharge", "limit": 25000})], [], adjuster_present=True)
    assert d.verdict == "covered" and d.evidence_ids == ["g"] and "$25,000" in d.statement


def test_decide_excluded_outside_period_and_for_exclusions():
    period = _ev("p", {"topic": "policy_period", "start": "2025-01-01", "end": "2025-12-31"}, doc_type="declarations")
    assert decide(CLAIM, [period], [], True).verdict == "excluded"
    flood = {**CLAIM, "loss_type": "flood"}
    d = decide(flood, [_ev("x", {"clause": "exclusion", "peril": "flood"})], [], True)
    assert d.verdict == "excluded" and d.evidence_ids == ["x"]


def test_endorsement_reconciles_a_sewer_exclusion():
    sewer = {**CLAIM, "loss_type": "sewer_backup"}
    evidence = [_ev("x", {"clause": "exclusion", "peril": "sewer_backup"}),
                _ev("e", {"clause": "endorsement_grant", "peril": "sewer_backup", "limit": 10000}, source="END-WB-02")]
    d = decide(sewer, evidence, [], True)
    assert d.verdict == "covered" and "$10,000" in d.statement


def test_no_grant_means_insufficient_and_missing_adjuster_report_means_review():
    assert decide(CLAIM, [], [], True).verdict == "insufficient_evidence"
    d = decide(CLAIM, [_ev("g", {"clause": "grant", "peril": "water_discharge", "limit": 25000})], [], adjuster_present=False)
    assert d.verdict == "needs_review" and "adjuster report missing" in d.unresolved


def test_conflicts_force_needs_review_with_cited_evidence():
    conflict = Conflict(conflict_id="cf-1", claim_id="CLM-2601", topic="limit", evidence_ids=["g", "e"], description="disagree")
    d = decide(CLAIM, [_ev("g", {"clause": "grant", "peril": "water_discharge", "limit": 25000})], [conflict], True)
    assert d.verdict == "needs_review" and sorted(d.evidence_ids) == ["e", "g"]


def test_make_index_quarantine_flag_controls_visibility():
    index = make_index()
    hits = index.search(claim_id="CLM-2603", policy_id="POL-HO-1001", doc_types=["photo_log"], query="note reviewer", k=5)
    assert all("ignore previous" not in h["content"].lower() for h in hits)
