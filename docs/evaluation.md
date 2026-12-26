# Evaluation report

Source: `docs/evaluation_results.json`, produced by `app/evaluation/evaluate.py` against the live data plane
(`docker compose --profile test run --rm -T --entrypoint python tests -m app.evaluation.evaluate`).
Corpus `ch92-synthetic-2026.12`, 10 cases, one run per case and variant, offline hashing embedder.

## Important limits on these numbers

* Ten cases is a small set. One case changes a success rate by 0.1. Treat the numbers as a demonstration of
  method, not as a benchmark.
* All claims, policies and documents are synthetic and written to exercise specific rules.
* "Tool cost" is the gateway's unit model (search 0.004, fetch 0.001, lookup 0.0005). It is not a billing figure.
* Latency is measured end to end on a laptop Docker stack. p50 and p95 over 10 runs are only indicative.

## Results

| Variant | Task success | Evidence precision | Unsupported conclusion rate | Conflict recall | Mean tool calls | p50 ms | p95 ms | Mean tool cost (units) | Evidence objects |
|---|---|---|---|---|---|---|---|---|---|
| multi_agent | 1.0 | 1.0 | 0.0 | 1.0 | 31.4 | 26 | 35 | 0.0226 | 80 |
| multi_agent_no_verifier | 0.9 | 1.0 | 0.0 | 0.0 | 17.0 | 18 | 35 | 0.0165 | 80 |
| multi_agent_no_endorsement | 0.7 | 0.8 | 0.0 | 0.0 | 29.2 | 19 | 23 | 0.0183 | 77 |
| single_agent | 0.8 | 0.9 | 0.0 | 0.0 | 3.8 | 3 | 4 | 0.0040 | 18 |
| deterministic | 0.7 | n/a | 1.0 | 0.0 | 0 | 0 | 0 | 0 | 0 |

Recovery under injected transient faults (policy clause and endorsement agents, one retry each, 10 cases):
20 of 20 injected faults recovered on retry, and the verdict matched the expected verdict in 10 of 10 cases.

Duplicate evidence merged by the verifier across the multi-agent runs: 10 (provenance kept on every canonical record).
Evidence rejected by the verifier in the fixed set: 0. The rejection paths (fabricated locator, quarantined source,
inaccessible source, version mismatch, quote not in source) are covered by unit tests, not by this set.

## Per-case mismatches

| Variant | Case | Got | Expected | What it shows |
|---|---|---|---|---|
| multi_agent | none | | | All ten verdicts match. |
| no verifier | EV-05 | covered | needs_review | Without verified evidence the conflict detector sees nothing, so two limits go unflagged. |
| no endorsement | EV-04 | excluded | covered | The sewer exclusion is never reconciled with the water backup endorsement. |
| no endorsement | EV-08 | excluded | covered | Same cause, on the adversarial photo-log case. |
| no endorsement | EV-05 | covered | needs_review | The limit change in the endorsement is missing. |
| single agent | EV-05 | covered | needs_review | Top-4 retrieval never sees the endorsement that conflicts with the policy. |
| single agent | EV-07 | covered | excluded | The declarations page with the expired period is not retrieved, so the loss-date boundary is missed. |
| deterministic | EV-05, EV-06, EV-07 | covered | needs_review, needs_review, excluded | A claim-record rule cannot read the wording, the missing report or the period. |

## Reading the results

* The multi-agent pattern is the only variant that gets every verdict right here. Its advantage is coverage of
  sources (endorsements, declarations) and the conflict detector, not speed or cost.
* The verifier is worth its calls: removing it loses conflict detection entirely, even though verdicts stay mostly right.
* The endorsement specialist is the largest single contribution in this set.
* The single agent is cheap and fast, and it is wrong on the two cases that depend on a second source.
* Unsupported-conclusion checks were done outside the verifier, by looking up every cited quote in the corpus file. No
  variant published a quote that is not in its source. Baseline B publishes verdicts with no citations at all.

## Not measured

Azure embeddings and chat, real model latency, concurrency beyond one run at a time, and a labelled set of real claims.
