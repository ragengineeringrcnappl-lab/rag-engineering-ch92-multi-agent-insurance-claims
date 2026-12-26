"""Evaluation harness: runs the fixed case set through the live data plane and prints JSON metrics.

Variants compared on the same cases:
  multi_agent            planner + specialists + verifier + supervisor (the chapter's pattern)
  multi_agent_no_verifier    ablation: verifier removed
  multi_agent_no_endorsement ablation: endorsement specialist removed
  single_agent           baseline A: one agent with sequential tools
  deterministic          baseline B: rule on the claim record, no retrieval

Metrics follow PRD section 11. Unsupported-conclusion checks are done independently of the verifier:
each cited quote is looked up in the corpus fixture file, not in the index.

Usage (inside the test image, stack running):
  docker compose --profile test run --rm -T --entrypoint python tests -m app.evaluation.evaluate
"""

from __future__ import annotations

import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

import httpx

from app.evaluation.cases import load_cases
from app.security.redaction import redact

CONTROL = os.getenv("CONTROL_PLANE_URL", "http://localhost:8102")
DATA = os.getenv("DATA_PLANE_URL", "http://localhost:8103")
CORPUS = Path(os.getenv("CORPUS_PATH", Path(__file__).resolve().parents[2] / "data" / "fixtures" / "claims_corpus.json"))
EVALUATOR = "cp-okafor"

VARIANTS: dict[str, dict] = {
    "multi_agent": {"mode": "multi_agent"},
    "multi_agent_no_verifier": {"mode": "multi_agent", "ablate": ["verifier"]},
    "multi_agent_no_endorsement": {"mode": "multi_agent", "ablate": ["endorsement"]},
    "single_agent": {"mode": "single_agent"},
    "deterministic": {"mode": "deterministic"},
}


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def _corpus_sections() -> dict[tuple[str, str, int], str]:
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    out = {}
    for doc in corpus["documents"]:
        for section in doc["sections"]:
            out[(doc["doc_id"], section["section"], section["page"])] = section["text"]
    return out


def _login(client: httpx.Client) -> str:
    response = client.post(f"{CONTROL}/v1/auth/login", json={"user_id": EVALUATOR}, timeout=10)
    response.raise_for_status()
    return response.json()["access_token"]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round(pct / 100 * len(ordered))) - 1))
    return ordered[index]


def _is_cited_quote_in_source(evidence: dict, sections: dict) -> bool:
    text = sections.get((evidence["source_id"], evidence["locator"]["section"], evidence["locator"]["page"]))
    return text is not None and _norm(redact(evidence["quoted_text"])) in _norm(redact(text))


def run_case(client: httpx.Client, token: str, case: dict, variant: dict, extra: dict | None = None) -> dict:
    body = {"claim_id": case["claim_id"], "question": case["question"], "wait": True, **variant, **(extra or {})}
    started = time.time()
    response = client.post(f"{DATA}/v1/investigations", json=body, headers={"Authorization": f"Bearer {token}"}, timeout=120)
    elapsed_ms = int((time.time() - started) * 1000)
    response.raise_for_status()
    result = response.json()
    return {"case_id": case["case_id"], "category": case["category"], "result": result, "elapsed_ms": elapsed_ms}


def score(rows: list[dict], cases: dict[str, dict], sections: dict, variant_name: str) -> dict:
    total = len(rows)
    correct = 0
    conflict_cases = [r for r in rows if cases[r["case_id"]]["expected_conflict"]]
    conflict_hits = 0
    cited = 0
    cited_expected = 0
    unsupported = 0
    published = 0
    durations, costs, calls, dupes, evidence_total, rejected = [], [], [], 0, 0, 0
    for row in rows:
        case = cases[row["case_id"]]
        result = row["result"]
        if result["verdict"] == case["expected_verdict"]:
            correct += 1
        if case["expected_conflict"] and result["conflicts"]:
            conflict_hits += 1
        durations.append(result["metrics"]["duration_ms"])
        costs.append(result["metrics"]["total_cost"])
        calls.append(result["metrics"]["tool_calls"])
        dupes += result["metrics"]["duplicates_merged"]
        evidence_total += result["metrics"]["evidence_count"]
        rejected += result["metrics"]["rejected_evidence"]
        if result["verdict"] != "insufficient_evidence" and result["findings"]:
            published += 1
            by_id = {e["evidence_id"]: e for e in result["evidence"]}
            cited_ids = sorted({i for f in result["findings"] for i in f["evidence_ids"]})
            if not cited_ids:
                unsupported += 1
            for eid in cited_ids:
                ev = by_id.get(eid)
                if ev is None or not _is_cited_quote_in_source(ev, sections):
                    unsupported += 1
                    break
            for eid in cited_ids:
                ev = by_id.get(eid)
                if ev is None:
                    continue
                cited += 1
                if ev["source_id"] in case["expected_sources"]:
                    cited_expected += 1
        elif result["verdict"] != "insufficient_evidence" and not result["findings"]:
            unsupported += 1
            published += 1
    return {
        "variant": variant_name,
        "cases": total,
        "task_success_rate": round(correct / total, 3),
        "evidence_precision": round(cited_expected / cited, 3) if cited else None,
        "unsupported_conclusion_rate": round(unsupported / published, 3) if published else 0.0,
        "conflict_detection_recall": round(conflict_hits / len(conflict_cases), 3) if conflict_cases else None,
        "duplicate_evidence_merged": dupes,
        "rejected_evidence": rejected,
        "mean_tool_calls": round(statistics.mean(calls), 2),
        "p50_latency_ms": int(statistics.median(durations)),
        "p95_latency_ms": int(_percentile(durations, 95)),
        "mean_tool_cost_usd": round(statistics.mean(costs), 4),
        "total_evidence": evidence_total,
    }


def main() -> None:
    cases_doc = load_cases()
    cases = {c["case_id"]: c for c in cases_doc["cases"]}
    sections = _corpus_sections()
    report: dict = {"corpus_version": json.loads(CORPUS.read_text())["corpus_version"], "cases": len(cases),
                    "variants": {}, "recovery": {}, "per_case": {}}
    with httpx.Client() as client:
        token = _login(client)
        for name, variant in VARIANTS.items():
            rows = [run_case(client, token, case, variant) for case in cases_doc["cases"]]
            report["variants"][name] = score(rows, cases, sections, name)
            report["per_case"][name] = [
                {"case_id": r["case_id"], "verdict": r["result"]["verdict"],
                 "expected": cases[r["case_id"]]["expected_verdict"], "status": r["result"]["status"],
                 "evidence": r["result"]["metrics"]["evidence_count"], "cost": r["result"]["metrics"]["total_cost"],
                 "duration_ms": r["result"]["metrics"]["duration_ms"]} for r in rows]

        # Recovery: transient faults on two specialists, one retry each. Recovered = same verdict as expected.
        fault = {"inject_transient_faults": {"policy_clause": 1, "endorsement": 1}}
        rows = [run_case(client, token, case, VARIANTS["multi_agent"], fault) for case in cases_doc["cases"]]
        injected = [t for r in rows for t in r["result"]["tasks"] if t["agent_type"] in ("policy_clause", "endorsement")]
        recovered_tasks = [t for t in injected if t["attempts"] >= 2 and t["status"] == "succeeded"]
        matched = sum(1 for r in rows if r["result"]["verdict"] == cases[r["case_id"]]["expected_verdict"])
        report["recovery"] = {
            "faults_injected": len(rows) * 2,
            "tasks_recovered_by_retry": len(recovered_tasks),
            "tasks_with_injected_fault": len(injected),
            "verdict_match_under_faults": round(matched / len(rows), 3),
        }
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
