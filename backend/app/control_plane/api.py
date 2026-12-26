"""Control plane API: identity, agent registry (tool permissions), run traces, cancellation, human review and audit.

Run: uvicorn app.control_plane.api:app --port 8001
Docs: http://localhost:8001/docs (Swagger)
The control plane never executes agents. It publishes the least-privilege manifest, lets a claims
professional approve or reject a brief (signed, separation of duties), and cancels runs.
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from app.audit.store import AuditStore
from app.config import load_settings
from app.control_plane import store
from app.models import LoginRequest, ReviewDecisionRequest, TokenResponse
from app.security.auth import (
    ROLE_ANALYST,
    ROLE_AUDITOR,
    ROLE_OPERATOR,
    ROLE_PROFESSIONAL,
    identity_from_header,
    require_role,
)
from app.security.permissions import AGENT_MANIFEST
from app.security.tokens import issue_token
import json
from pathlib import Path

ERROR_401 = {"description": "Missing or invalid bearer token"}
ERROR_403 = {"description": "Role or separation-of-duties rule forbids this action"}
ERROR_404 = {"description": "Not found, or not visible to the caller"}
TOKEN_TTL_SECONDS = 3600

TAGS = [
    {"name": "auth", "description": "Demo sign-in. Production uses OIDC (Microsoft Entra ID)."},
    {"name": "registry", "description": "Agent manifest: each agent type and the only tools it may call."},
    {"name": "runs", "description": "Investigation runs, traces and cancellation."},
    {"name": "review", "description": "Human review of investigation briefs. Signed and separated from the requester."},
    {"name": "audit", "description": "Append-only audit trail (auditors only)."},
    {"name": "health", "description": "Liveness."},
]


def _identities() -> list[dict]:
    path = Path(load_settings().identity_fixture_path)
    return json.loads(path.read_text(encoding="utf-8"))["identities"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=5, open=True, timeout=30,
                          kwargs={"row_factory": dict_row})
    app.state.settings = settings
    app.state.pool = pool
    app.state.audit = AuditStore(pool)
    yield
    pool.close()


app = FastAPI(
    title="Multi-Agent Insurance Claims — Control Plane",
    version="1.0.0",
    summary="Identity, agent permission manifest, run traces, cancellation, human review and audit (Chapter 92).",
    description="The data plane runs investigations. This service governs them: who may see what, what each agent may do, "
                "and who signs off the final brief.",
    openapi_tags=TAGS,
    lifespan=lifespan,
)


def get_settings(request: Request):
    return request.app.state.settings


def get_pool(request: Request):
    return request.app.state.pool


def get_identity(request: Request, authorization: str | None = Header(default=None)) -> dict:
    return identity_from_header(authorization, request.app.state.settings.identity_secret)


class RegistryEntry(BaseModel):
    agent_type: str
    tools: list[str]
    critical: bool
    doc_types: list[str]
    purpose: str


class CancelResponse(BaseModel):
    run_id: str
    status: str
    cancel_requested: bool


class ReviewDecisionResponse(BaseModel):
    run_id: str
    decision: str
    reviewer_id: str
    signature: str
    approvals: list[dict] = []


@app.get("/health", tags=["health"], summary="Liveness")
def health() -> dict:
    return {"status": "ok", "service": "control-plane"}


@app.post(
    "/v1/auth/login",
    tags=["auth"],
    summary="Sign in with a demo identity and receive a signed token",
    response_model=TokenResponse,
    responses={403: {"description": "Demo identities are disabled"}, 404: {"description": "Unknown demo identity"}},
)
def login(body: LoginRequest, settings=Depends(get_settings)) -> TokenResponse:
    if not settings.demo_identity_enabled:
        raise HTTPException(status_code=403, detail="demo identities are disabled")
    user = next((u for u in _identities() if u["user_id"] == body.user_id), None)
    if user is None:
        raise HTTPException(status_code=404, detail="unknown demo identity")
    claims = {"sub": user["user_id"], "display_name": user["display_name"], "roles": user["roles"],
              "claim_scope": user["claim_scope"]}
    token = issue_token(claims, settings.identity_secret, TOKEN_TTL_SECONDS)
    return TokenResponse(access_token=token, expires_in=TOKEN_TTL_SECONDS, subject_id=user["user_id"],
                         display_name=user["display_name"], roles=user["roles"], claim_scope=user["claim_scope"])


@app.get("/v1/agents", tags=["registry"], summary="Agent manifest and tool permissions", response_model=list[RegistryEntry],
         responses={401: ERROR_401})
def agent_registry(identity: dict = Depends(get_identity)) -> list[RegistryEntry]:
    return [RegistryEntry(agent_type=k, tools=v["tools"], critical=v["critical"], doc_types=v["doc_types"],
                          purpose=v["purpose"]) for k, v in AGENT_MANIFEST.items()]


@app.get("/v1/runs", tags=["runs"], summary="List investigation runs (analysts see their own)",
         responses={401: ERROR_401})
def list_runs(limit: int = Query(default=50, ge=1, le=200), pool=Depends(get_pool),
              identity: dict = Depends(get_identity)) -> list[dict]:
    return store.list_runs(pool, identity, limit)


@app.get("/v1/runs/{run_id}", tags=["runs"], summary="Read one run's header and configuration",
         responses={401: ERROR_401, 403: ERROR_403, 404: ERROR_404})
def get_run(run_id: str, pool=Depends(get_pool), identity: dict = Depends(get_identity)) -> dict:
    run = store.get_run(pool, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if ROLE_ANALYST in identity["roles"] and run["requested_by"] != identity["sub"]:
        raise HTTPException(status_code=403, detail="analysts can read only their own runs")
    run.pop("result", None)
    return run


@app.get("/v1/runs/{run_id}/trace", tags=["runs"],
         summary="Shared-state event log for a run: every agent write, verification, merge, finding and task result",
         responses={401: ERROR_401, 403: ERROR_403, 404: ERROR_404})
def run_trace(run_id: str, pool=Depends(get_pool), identity: dict = Depends(get_identity)) -> dict:
    run = store.get_run(pool, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if ROLE_ANALYST in identity["roles"] and run["requested_by"] != identity["sub"]:
        raise HTTPException(status_code=403, detail="analysts can read only their own runs")
    trace = store.trace(pool, run_id)
    trace["stop_reason"] = run["stop_reason"]
    trace["status"] = run["status"]
    return trace


@app.post("/v1/runs/{run_id}/cancel", tags=["runs"], summary="Request cancellation of a running investigation",
          description="Sets the cancel flag. Outstanding work stops and no agent may write after the flag is seen.",
          response_model=CancelResponse,
          responses={401: ERROR_401, 403: ERROR_403, 404: ERROR_404})
def cancel_run(run_id: str, pool=Depends(get_pool), identity: dict = Depends(get_identity)) -> CancelResponse:
    run = store.get_run(pool, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    allowed = run["requested_by"] == identity["sub"] or ROLE_OPERATOR in identity["roles"] or ROLE_PROFESSIONAL in identity["roles"]
    if not allowed:
        raise HTTPException(status_code=403, detail="only the requester, an operator or a claims professional can cancel")
    row = store.request_cancel(pool, run_id)
    return CancelResponse(run_id=run_id, status=row["status"], cancel_requested=row["cancel_requested"])


@app.get("/v1/reviews", tags=["review"], summary="Review queue (claims professionals and auditors)",
         responses={401: ERROR_401, 403: ERROR_403})
def list_reviews(status_filter: Literal["pending", "accept_brief", "request_more_evidence", "reject_brief"] | None = Query(
                     default=None, alias="status"),
                 pool=Depends(get_pool), identity: dict = Depends(get_identity)) -> list[dict]:
    require_role(identity, ROLE_PROFESSIONAL, ROLE_AUDITOR)
    return store.list_reviews(pool, status_filter)


@app.post(
    "/v1/reviews/{run_id}/decision",
    tags=["review"],
    summary="Accept, reject or request more evidence for an investigation brief",
    description="Only a claims professional can decide, and never the analyst who requested the run. The decision is "
                "HMAC-signed and stored in an append-only table. The brief is advice: the claim decision is the professional's.",
    response_model=ReviewDecisionResponse,
    responses={401: ERROR_401, 403: {"description": "Not a claims professional, or the requester (separation of duties)"},
               404: ERROR_404, 409: {"description": "The run has not finished yet"}},
)
def decide_review(run_id: str, body: ReviewDecisionRequest, request: Request, pool=Depends(get_pool),
                  settings=Depends(get_settings), identity: dict = Depends(get_identity)) -> ReviewDecisionResponse:
    require_role(identity, ROLE_PROFESSIONAL)
    run = store.get_run(pool, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run["requested_by"] == identity["sub"]:
        raise HTTPException(status_code=403, detail="separation of duties: the requester cannot decide their own run")
    if run["status"] == "running":
        raise HTTPException(status_code=409, detail="the run has not finished yet")
    result = store.decide_review(pool, run_id, identity["sub"], body.decision, body.note, settings.decision_signing_key)
    if result is None:
        raise HTTPException(status_code=404, detail="run has no review record")
    request.app.state.audit.record(
        request_id=f"req-{int(time.time() * 1000)}", service_identity="control-plane", resource="review",
        action=body.decision, decision="recorded", subject_id=identity["sub"], run_id=run_id,
        detail={"signature_alg": "HMAC-SHA256"},
    )
    return ReviewDecisionResponse(run_id=run_id, decision=body.decision, reviewer_id=identity["sub"],
                                  signature=result["signature"], approvals=store.get_approvals(pool, run_id))


@app.get("/v1/runs/{run_id}/approvals", tags=["review"], summary="Signed approval records for a run",
         responses={401: ERROR_401, 403: ERROR_403, 404: ERROR_404})
def run_approvals(run_id: str, pool=Depends(get_pool), identity: dict = Depends(get_identity)) -> list[dict]:
    require_role(identity, ROLE_PROFESSIONAL, ROLE_AUDITOR)
    return store.get_approvals(pool, run_id)


@app.get("/v1/audit/events", tags=["audit"], summary="Latest audit events (append-only, auditors only)",
         responses={401: ERROR_401, 403: ERROR_403})
def audit_events(request: Request, limit: int = Query(default=100, ge=1, le=500),
                 identity: dict = Depends(get_identity)) -> list[dict]:
    require_role(identity, ROLE_AUDITOR)
    return request.app.state.audit.list_events(limit)
