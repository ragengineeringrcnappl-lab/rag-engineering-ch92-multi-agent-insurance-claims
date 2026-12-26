# Chapter 92 — Multi-Agent Insurance Claims

A claims investigation assistant for property and casualty insurance, built from the Chapter 92 PRD of
*Complete RAG Engineering*. A planner splits one coverage question into bounded tasks. Specialist agents read the policy
wording, endorsements, adjuster reports and correspondence. A verifier re-reads every source. A supervisor publishes only
verified findings and flags contradictions. A claims professional makes the decision.

All claims, policies, claimants and documents are **synthetic**. The SSNs in the corpus are fake and exist to test redaction.

## Quick start

```bash
docker compose build migrate          # build the backend image once
docker compose up --build             # postgres, migrate, control-plane, data-plane, frontend
```

| What | URL |
|---|---|
| UI | http://localhost:8201 |
| Control plane (API, Swagger) | http://localhost:8102 · http://localhost:8102/docs |
| Data plane (API, Swagger) | http://localhost:8103 · http://localhost:8103/docs |
| PostgreSQL 17 + pgvector | localhost:5441 (user `claims`, database `claims_investigation`) |

Demo sign-in (no passwords) is in the UI's top bar: `an-patel` and `an-brooks` (claims analysts), `cp-okafor`
(claims professional and reviewer), `op-chen` (platform operator), `aud-lin` (compliance auditor).

Stop with `docker compose down` (volumes are kept; add `-v` to drop the database).

## Tests

```bash
docker compose --profile test run --rm tests          # unit tests + live end-to-end tests (LIVE_STACK=1)
```

Last run: **90 passed**: 73 unit tests (no network, no database) and 17 live tests against the running stack.

Unit tests can run without Docker in a virtual environment outside the project folder:

```bash
python3 -m venv /path/outside/box-sync/venv && /path/outside/box-sync/venv/bin/pip install -r backend/requirements.txt
cd backend && /path/outside/box-sync/venv/bin/python -m pytest -q -p no:cacheprovider
```

The unit tests cover the PRD acceptance criteria: schema-validated results, deadlines, retry ceilings, cost and action
budgets, cancellation with no late writes, fabricated and inaccessible locators, duplicate merge with provenance,
conflict surfacing, supervisor refusal of unsupported findings, least-privilege manifests, escalation refusal, prompt
injection quarantine, redaction, signed records, and the OpenAPI documentation of every endpoint.

The live tests cover the same criteria end to end: scope and tenancy, contradiction routing, quarantine and redaction
through the real database, recovery under injected faults, cancellation of a running investigation, signed review with
separation of duties, auditor-only reads, append-only tables enforced by the database, and idempotent ingestion.

## Architecture

```
 Browser (React, nginx :8201)
    │  /api/control/*            /api/data/*
    ▼                            ▼
 Control plane :8102          Data plane :8103  (LangGraph)
 identity · agent manifest    planner → policy_clause → endorsement → document_examiner
 run trace · cancel           → chronology → verifier → conflict_detector → supervisor
 signed review · audit                 │ every tool call through the ToolGateway
        │                               ▼
        └──────────────► PostgreSQL 17 + pgvector
                          claims.*   documents, chunks (HNSW), policies, claims
                          runs.*     investigation_runs, state_events (append-only),
                                     reviews, approvals (append-only)
                          audit.*    events (append-only)
```

* **One file per agent** under `backend/app/agents/` (planner, policy clause, endorsement, document examiner,
  chronology, verifier, conflict detector, supervisor). The baseline agent is in `backend/app/baselines/`.
* **Shared state** is an append-only event log with schema validation, redaction on write, no overwrites and no
  impersonation (`backend/app/orchestration/state.py`).
* **Least privilege**: each agent type has a tool manifest (`backend/app/security/permissions.py`). A task can be granted
  a subset of it, never more. The control plane publishes the manifest at `GET /v1/agents`.
* **Task contracts**: deadline, retry ceiling, cost and action budgets, and cancellation (`backend/app/orchestration/`).
* **Verifier**: re-fetches each locator, checks quarantine, claim scope, version and quote, and merges duplicates with
  their provenance.
* **Supervisor**: publishes a finding only when every cited evidence id is verified.
* **Ingestion**: validate → scan for prompt injection (quarantine) → chunk (LangChain) → embed → upsert, idempotent by
  content hash (`backend/app/ingestion/pipeline.py`).

Architecture decision: `docs/adr/ADR-001-supervised-planner-workers-with-verifier.md`.

## Screenshots

Captured from the running stack by `scripts/take_screenshots.py`.

**Investigation: covered claim with cited evidence**

![Investigate a covered water-discharge claim](docs/screenshots/01-investigate-covered.png)

**Investigation: contradictory limits routed to human review**

![Conflicting limits flagged for review](docs/screenshots/02-investigate-conflict.png)

**Claims in scope**

![Claims](docs/screenshots/03-claims.png)

**Run trace: append-only shared-state events**

![Run trace](docs/screenshots/04-run-trace.png)

**Human review queue (signed, separation of duties)**

![Human review](docs/screenshots/05-human-review.png)

**Agent registry: least-privilege tool matrix**

![Agent registry](docs/screenshots/06-agent-registry.png)

**Audit trail (auditors only)**

![Audit trail](docs/screenshots/07-audit-trail.png)

**Ingestion pipeline with quarantine count**

![Ingestion](docs/screenshots/08-ingestion.png)

**API reference generated from the live OpenAPI documents**

![API reference](docs/screenshots/09-api-reference.png)

**Knowledge Base: About this Project**

![About this project](docs/screenshots/10-kb-about.png)

**Knowledge Base: Term Glossary**

![Term glossary](docs/screenshots/11-kb-glossary.png)

**Knowledge Base: Tools & Frameworks**

![Tools and frameworks](docs/screenshots/12-kb-tools.png)

**Knowledge Base: Explain the Code**

![Explain the code](docs/screenshots/13-kb-code.png)

**Check My Understanding (last item in the left menu)**

![Check my understanding](docs/screenshots/14-check-understanding.png)

## Knowledge Base (in the UI)

Left menu, *Knowledge Base* group, in order: **About this Project**, **Term Glossary**, **Tools & Frameworks** (every
technology and the file where it is used), **Explain the Code** (one investigation followed through 14 steps, each naming
its files). **Check My Understanding** sits at the bottom of the left menu, with seven questions for each of the four
Knowledge Base topics.

## API

Every operation has a summary, tags, response models and documented error responses. The UI's *API reference* page renders
the live OpenAPI documents of both services. Swagger is at `/docs` on each service.

Control plane (`:8102`):

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/auth/login` | Demo sign-in, returns a signed token |
| GET | `/v1/agents` | Agent manifest and tool permissions |
| GET | `/v1/runs` | Runs (analysts see their own) |
| GET | `/v1/runs/{run_id}` | Run header and configuration |
| GET | `/v1/runs/{run_id}/trace` | Shared-state event log |
| POST | `/v1/runs/{run_id}/cancel` | Request cancellation |
| GET | `/v1/runs/{run_id}/approvals` | Signed approval records |
| GET | `/v1/reviews` | Review queue |
| POST | `/v1/reviews/{run_id}/decision` | Accept, reject or request more evidence (signed) |
| GET | `/v1/audit/events` | Audit trail (auditors only) |
| GET | `/health` | Liveness |

Data plane (`:8103`):

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/investigations` | Run an investigation (`multi_agent`, `single_agent` or `deterministic`; `wait=false` for background) |
| GET | `/v1/investigations/{run_id}` | Stored result or current status |
| GET | `/v1/claims`, `/v1/claims/{claim_id}` | Claims in the caller's scope |
| GET | `/v1/documents` | Document metadata (no chunk text) |
| POST | `/v1/ingest` | Run ingestion (operators only) |
| GET | `/v1/evaluation/cases` | Evaluation cases with expected verdicts |
| GET | `/v1/status` | Counts, feature flags, fault-injection setting |
| GET | `/health` | Liveness |

## Evaluation

`docs/evaluation.md` reports task success, evidence precision, unsupported-conclusion rate, conflict recall, tool calls,
latency and tool cost for the multi-agent pattern, two ablations, the single-agent baseline and the deterministic baseline,
plus recovery under injected faults. Raw numbers: `docs/evaluation_results.json`. In short, the multi-agent pattern got all
10 verdicts right; the single agent got 8 of 10, and the deterministic rule got 7 of 10. The cost is about eight times the
tool calls of the single agent. The set is small (10 cases), so read it as a method, not a benchmark.

Reproduce (stack running):

```bash
docker compose --profile test run --rm -T --entrypoint python tests -m app.evaluation.evaluate > docs/evaluation_results.json
```

## Feature flags

Read by `backend/app/feature_flags.py` from `FF_*` environment variables:

| Flag | Default | Effect |
|---|---|---|
| `FF_AZURE_EMBEDDINGS_ENABLED` | false | Azure OpenAI `text-embedding-3-large` at 1536 dimensions instead of the offline embedder |
| `FF_AZURE_CHAT_ENABLED` | false | Azure chat rewrites the supervisor's sentence for readability; it never changes the verdict |
| `FF_INJECTION_QUARANTINE_ENABLED` | true | Quarantine chunks that match prompt-injection patterns at ingestion |

Other settings: `ALLOW_FAULT_INJECTION` (latency and transient-fault hooks, dev only), `DEMO_IDENTITY_ENABLED`,
`DEFAULT_BUDGET_COST`, `DEFAULT_DEADLINE_SECONDS`. `.env.example` lists them all. Production refuses the development
secrets and the demo identities (`backend/app/config.py`).

## Layout

```
backend/app/agents/          one file per agent, plus toolkit.py (shared extraction helpers) and planner_agent.py
backend/app/baselines/       single-agent baseline and deterministic baseline
backend/app/orchestration/   ToolGateway, RunContext, shared state, task runner
backend/app/workflows/       LangGraph investigation graph
backend/app/security/        tokens, signing, permission manifest, injection scanner, redaction, auth helpers
backend/app/ingestion/       fact rules, chunking, ingestion pipeline
backend/app/retrieval/       memory index (tests) and pgvector index
backend/app/control_plane/   control-plane API and store
backend/app/data_plane/      data-plane API and investigation service
backend/app/evaluation/      evaluation harness
backend/data/fixtures/       synthetic corpus, identities, evaluation cases
backend/tests/               unit tests and live end-to-end tests
frontend/                    React UI (Vite), nginx proxy
scripts/take_screenshots.py  Playwright capture of the UI
docs/                        ADR-001, evaluation report, screenshots
deploy/azure/main.bicep      Azure sketch (not validated)
```

## Limitations

* **Synthetic data only.** Seven claims, four policies, 24 documents, ten evaluation cases. The corpus is written to exercise
  specific rules.
* **Simple verdict rules.** The decision logic in `supervisor_agent.decide()` is short and deterministic. It teaches the
  pattern; it is not a coverage engine and does not replace a claims professional.
* **Offline embedder by default.** The hashing embedder is lexical. Azure `text-embedding-3-large` is wired behind
  `FF_AZURE_EMBEDDINGS_ENABLED` and was **not run** here.
* **Azure is not deployed.** `deploy/azure/main.bicep` is a sketch and is **not validated**: no Azure CLI was available.
* **Demo identity provider.** Passwords are absent and tokens are HMAC-signed with a shared secret. Production needs Microsoft
  Entra ID and asymmetric keys for approvals.
* **Fault-injection hooks** (`simulate_latency_ms`, `inject_transient_faults`) exist for tests and demos and are refused when
  `ALLOW_FAULT_INJECTION` is false.
* **Evaluation scale.** Single run per case, ten cases, laptop Docker. Latency and cost figures are indicative only.
* **Not built:** the event-driven blackboard alternative and multi-agent debate (see the ADR for the reasons).
