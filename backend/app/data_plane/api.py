"""Data plane API: investigation runs, claims, documents and ingestion.

Run: uvicorn app.data_plane.api:app --port 8000
Docs: http://localhost:8000/docs (Swagger)   http://localhost:8000/redoc
Every investigation is checked against the caller's claim scope and executes the LangGraph workflow.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from app.config import load_settings
from app.data_plane.service import create_run, execute_run, load_claim, run_in_background
from app.feature_flags import load_flags
from app.ingestion.pipeline import CorpusError, ingest, load_corpus
from app.llm.answerer import build_answerer
from app.llm.embeddings import build_embedder
from app.models import InvestigationRequest, InvestigationResult
from app.retrieval.index import PgIndex
from app.runtime import Deps
from app.security.auth import ROLE_ANALYST, ROLE_OPERATOR, ROLE_PROFESSIONAL, can_see_claim, identity_from_header, require_role
from app.workflows.investigation_graph import build_investigation_graph
from app.evaluation.cases import load_cases

ERROR_401 = {"description": "Missing or invalid bearer token"}
ERROR_403 = {"description": "Role or claim scope does not allow this action"}
ERROR_404 = {"description": "Not found, or not visible to the caller"}

TAGS = [
    {"name": "investigations", "description": "Start, read and inspect multi-agent claim investigations."},
    {"name": "claims", "description": "Claims visible to the caller's scope."},
    {"name": "documents", "description": "Document metadata. Chunk text is not returned from these endpoints."},
    {"name": "ingestion", "description": "Corpus ingestion pipeline: validate, scan for injection, chunk, embed, upsert."},
    {"name": "evaluation", "description": "Evaluation cases used by the multi-agent, single-agent and deterministic comparison."},
    {"name": "status", "description": "Service status and feature flags."},
    {"name": "health", "description": "Liveness."},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    flags = load_flags()
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=10, open=True, timeout=30,
                          kwargs={"row_factory": dict_row})
    embedder = build_embedder(settings, flags)
    deps = Deps(settings=settings, flags=flags, pool=pool, embedder=embedder,
                index=PgIndex(pool, embedder, settings.embedding_model_id), audit=None,
                graph=build_investigation_graph(), titles={}, answerer=build_answerer(flags))
    app.state.deps = deps
    if settings.ingest_on_start:
        corpus = load_corpus(settings.corpus_path)
        ingest(pool, embedder, corpus, settings.embedding_model_id, flags["injection_quarantine_enabled"])
    yield
    pool.close()


app = FastAPI(
    title="Multi-Agent Insurance Claims — Data Plane",
    version="1.0.0",
    summary="Multi-agent investigation runs over synthetic claims (Chapter 92).",
    description=(
        "A planner delegates bounded tasks to specialist agents. A verifier re-reads every source locator, "
        "and a supervisor publishes only verified findings. A claims professional makes the final decision "
        "on the control plane. Synthetic data only."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)


def get_deps(request: Request) -> Deps:
    return request.app.state.deps


def get_identity(deps: Deps = Depends(get_deps), authorization: str | None = Header(default=None)) -> dict:
    return identity_from_header(authorization, deps.settings.identity_secret)


class StatusResponse(BaseModel):
    service: str = "data-plane"
    embedding_model: str
    feature_flags: dict[str, bool]
    fault_injection_enabled: bool
    documents: int
    chunks: int
    quarantined_chunks: int
    corpus_claims: int


class IngestReport(BaseModel):
    documents_total: int
    documents_written: int
    documents_skipped: int
    chunks_written: int
    chunks_quarantined: int


@app.get("/health", tags=["health"], summary="Liveness")
def health() -> dict:
    return {"status": "ok", "service": "data-plane"}


@app.post(
    "/v1/investigations",
    tags=["investigations"],
    summary="Run a multi-agent investigation on one claim",
    description=(
        "Plans and executes the LangGraph workflow: policy clause, endorsement, document examiner, chronology, "
        "verifier, conflict detector and supervisor. Modes: `multi_agent` (default), `single_agent` (baseline A), "
        "`deterministic` (baseline B). With `wait=false` the run continues in the background (202). "
        "`simulate_latency_ms` and `inject_transient_faults` are fault-injection hooks that work only when "
        "ALLOW_FAULT_INJECTION is true (never in production)."
    ),
    response_model=InvestigationResult,
    responses={
        200: {"description": "Investigation finished. The status field says whether it completed or stopped."},
        202: {"description": "Investigation accepted and running in the background."},
        400: {"description": "Fault injection requested but disabled on this deployment"},
        401: ERROR_401, 403: ERROR_403, 404: ERROR_404,
    },
)
def start_investigation(request: InvestigationRequest, deps: Deps = Depends(get_deps),
                        identity: dict = Depends(get_identity)):
    require_role(identity, ROLE_ANALYST, ROLE_PROFESSIONAL)
    claim = load_claim(deps.pool, request.claim_id)
    if claim is None or not can_see_claim(identity, request.claim_id):
        raise HTTPException(status_code=404, detail="claim not found or not in your scope")
    if (request.simulate_latency_ms or request.inject_transient_faults) and not deps.settings.allow_fault_injection:
        raise HTTPException(status_code=400, detail="fault injection is disabled on this deployment")
    run_id = create_run(deps.pool, claim=claim, request=request, requested_by=identity["sub"])
    if not request.wait:
        run_in_background(deps, run_id, claim, request, identity["sub"])
        return JSONResponse(status_code=202, content={"run_id": run_id, "status": "running"})
    return execute_run(deps, run_id, claim, request, identity["sub"])


@app.get(
    "/v1/investigations/{run_id}",
    tags=["investigations"],
    summary="Read a stored investigation result or its current status",
    responses={401: ERROR_401, 403: ERROR_403, 404: ERROR_404},
)
def get_investigation(run_id: str, deps: Deps = Depends(get_deps), identity: dict = Depends(get_identity)) -> dict:
    with deps.pool.connection() as conn:
        row = conn.execute(
            "SELECT claim_id, status, stop_reason, result, requested_by FROM runs.investigation_runs WHERE run_id = %s",
            (run_id,),
        ).fetchone()
    if row is None or not can_see_claim(identity, row["claim_id"]):
        raise HTTPException(status_code=404, detail="run not found")
    if row["result"] is None:
        return {"run_id": run_id, "status": row["status"], "stop_reason": row["stop_reason"]}
    return row["result"]


@app.get("/v1/claims", tags=["claims"], summary="List claims visible to the caller",
         responses={401: ERROR_401})
def list_claims(deps: Deps = Depends(get_deps), identity: dict = Depends(get_identity)) -> list[dict]:
    with deps.pool.connection() as conn:
        rows = conn.execute(
            """SELECT c.claim_id, c.policy_id, c.loss_date, c.reported_date, c.loss_type, c.loss_description,
                      c.amount_claimed, c.assigned_analyst, c.status, p.status AS policy_status
               FROM claims.claims c JOIN claims.policies p ON p.policy_id = c.policy_id ORDER BY c.claim_id"""
        ).fetchall()
    out = []
    for row in rows:
        if can_see_claim(identity, row["claim_id"]):
            row["loss_date"] = row["loss_date"].isoformat()
            row["reported_date"] = row["reported_date"].isoformat()
            row["amount_claimed"] = float(row["amount_claimed"])
            out.append(row)
    return out


@app.get("/v1/claims/{claim_id}", tags=["claims"], summary="Read one claim record",
         responses={401: ERROR_401, 404: ERROR_404})
def get_claim(claim_id: str, deps: Deps = Depends(get_deps), identity: dict = Depends(get_identity)) -> dict:
    claim = load_claim(deps.pool, claim_id)
    if claim is None or not can_see_claim(identity, claim_id):
        raise HTTPException(status_code=404, detail="claim not found or not in your scope")
    return claim


@app.get("/v1/documents", tags=["documents"], summary="Document metadata for the caller's claims",
         responses={401: ERROR_401})
def list_documents(deps: Deps = Depends(get_deps), identity: dict = Depends(get_identity)) -> list[dict]:
    with deps.pool.connection() as conn:
        rows = conn.execute(
            """SELECT doc_id, policy_id, claim_id, doc_type, title, source_version, access_scope, chunk_count,
                      quarantined_count, embedding_model, ingested_at FROM claims.documents ORDER BY doc_id"""
        ).fetchall()
    out = []
    for row in rows:
        if row["claim_id"] is None or can_see_claim(identity, row["claim_id"]):
            row["ingested_at"] = row["ingested_at"].isoformat()
            out.append(row)
    return out


@app.post("/v1/ingest", tags=["ingestion"], summary="Run the ingestion pipeline on the configured corpus",
          response_model=IngestReport,
          responses={401: ERROR_401, 403: ERROR_403, 422: {"description": "Corpus failed validation"}})
def run_ingestion(deps: Deps = Depends(get_deps), identity: dict = Depends(get_identity)) -> IngestReport:
    require_role(identity, ROLE_OPERATOR)
    try:
        corpus = load_corpus(deps.settings.corpus_path)
    except CorpusError as exc:
        raise HTTPException(status_code=422, detail=f"corpus failed validation: {exc}") from exc
    report = ingest(deps.pool, deps.embedder, corpus, deps.settings.embedding_model_id,
                    deps.flags["injection_quarantine_enabled"])
    return IngestReport(**report)


@app.get("/v1/evaluation/cases", tags=["evaluation"], summary="Evaluation cases with expected verdicts",
         responses={401: ERROR_401})
def evaluation_cases(identity: dict = Depends(get_identity)) -> dict:
    return load_cases()


@app.get("/v1/status", tags=["status"], summary="Index counts, feature flags and fault-injection setting",
         response_model=StatusResponse)
def service_status(deps: Deps = Depends(get_deps)) -> StatusResponse:
    with deps.pool.connection() as conn:
        counts = conn.execute(
            """SELECT (SELECT count(*) FROM claims.documents) AS documents,
                      (SELECT count(*) FROM claims.chunks) AS chunks,
                      (SELECT count(*) FROM claims.chunks WHERE quarantined) AS quarantined,
                      (SELECT count(*) FROM claims.claims) AS claims"""
        ).fetchone()
    return StatusResponse(
        embedding_model=deps.settings.embedding_model_id, feature_flags=deps.flags,
        fault_injection_enabled=deps.settings.allow_fault_injection, documents=counts["documents"],
        chunks=counts["chunks"], quarantined_chunks=counts["quarantined"], corpus_claims=counts["claims"],
    )
