import json
import pytest

from app.ingestion.chunking import chunk_text
from app.ingestion.facts import extract_facts, split_sentences
from app.ingestion.pipeline import CorpusError, build_chunks, content_sha256, load_corpus, validate_references
from app.llm.embeddings import HashingEmbeddings
from app.llm.budget import approx_tokens, fit_context, truncate_to_tokens
from tests.helpers import CORPUS, CORPUS_PATH


def test_clause_facts_for_grant_exclusion_endorsement_and_limit_change():
    assert extract_facts("Sudden and accidental discharge of water from plumbing is covered up to the Personal Property limit of $25,000.", "policy_form") == {
        "clause": "grant", "peril": "water_discharge", "limit": 25000}
    assert extract_facts("We do not cover loss caused by flood, surface water, or waves.", "policy_form")["clause"] == "exclusion"
    assert extract_facts("This endorsement adds coverage for water backup through sewers or drains up to $10,000.", "endorsement") == {
        "clause": "endorsement_grant", "peril": "sewer_backup", "limit": 10000}
    assert extract_facts("The Personal Property limit is changed to $15,000 for all water losses.", "endorsement") == {
        "clause": "limit_change", "peril": "water_discharge", "limit": 15000}


def test_date_period_amount_and_cause_facts():
    assert extract_facts("Policy period 2026-01-01 to 2026-12-31.", "declarations") == {
        "topic": "policy_period", "start": "2026-01-01", "end": "2026-12-31"}
    assert extract_facts("Loss date 2026-03-14.", "adjuster_report") == {"topic": "date", "event": "loss", "date": "2026-03-14"}
    assert extract_facts("Adjuster inspected the property on 2026-03-18.", "adjuster_report")["event"] == "inspection"
    assert extract_facts("Total repair estimate $8,400 for flooring.", "repair_invoice") == {"topic": "amount", "amount": 8400}
    assert extract_facts("The cause was surface water from the river overflow.", "adjuster_report") == {"topic": "cause", "peril": "flood"}
    assert extract_facts("Dwelling limit is generous.", "declarations") == {}


def test_sentence_split_and_chunking_respect_boundaries():
    assert split_sentences("One thing. Two things! Three?") == ["One thing.", "Two things!", "Three?"]
    long_text = " ".join(f"Sentence number {i} says something about coverage." for i in range(80))
    pieces = chunk_text(long_text)
    assert len(pieces) > 1 and all(len(p) <= 500 for p in pieces)
    assert chunk_text("   ") == []


def test_embeddings_are_deterministic_and_normalised():
    emb = HashingEmbeddings(64)
    a, b = emb.embed_query("water backup sewer"), emb.embed_query("water backup sewer")
    assert a == b and len(a) == 64
    assert abs(sum(x * x for x in a) - 1.0) < 1e-6


def test_budget_helpers_truncate_and_fit():
    assert len(truncate_to_tokens("a b c d e f g h i j", 4).split()) == 3
    kept = fit_context([{"content": "word " * 100}, {"content": "word " * 100}], approx_tokens("word " * 120))
    assert len(kept) == 1


def test_corpus_loads_and_references_are_consistent():
    assert len(CORPUS.claims) == 7 and len(CORPUS.policies) == 4
    assert CORPUS.synthetic_notice


def test_corpus_rejects_unknown_policy_and_misplaced_claim_documents(tmp_path):
    raw = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    bad = json.loads(json.dumps(raw))
    bad["claims"][0]["policy_id"] = "POL-NOPE"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(CorpusError, match="unknown policy"):
        load_corpus(path)

    bad = json.loads(json.dumps(raw))
    policy_doc = next(d for d in bad["documents"] if d["doc_type"] == "policy_form")
    policy_doc["claim_id"] = "CLM-2601"
    path.write_text(json.dumps(bad))
    with pytest.raises(CorpusError, match="must not name a claim"):
        load_corpus(path)

    bad = json.loads(json.dumps(raw))
    adjuster = next(d for d in bad["documents"] if d["doc_type"] == "adjuster_report")
    adjuster["claim_id"] = None
    path.write_text(json.dumps(bad))
    with pytest.raises(CorpusError, match="must name a claim"):
        load_corpus(path)


def test_injection_is_quarantined_and_only_that_chunk():
    chunks = build_chunks(CORPUS)
    quarantined = [c for c in chunks if c.quarantined]
    assert [(c.doc_id, c.section) for c in quarantined] == [("PHOTO-2603", "Reviewer note")]
    assert "ignore_instructions" in quarantined[0].quarantine_reasons
    clean = build_chunks(CORPUS, quarantine_enabled=False)
    assert not any(c.quarantined for c in clean)


def test_document_hash_changes_when_content_changes():
    doc = CORPUS.documents[0]
    changed = doc.model_copy(update={"source_version": "HO3-2024.3"})
    assert content_sha256(doc) != content_sha256(changed)
    assert content_sha256(doc) == content_sha256(doc.model_copy())
