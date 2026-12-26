"""Typed contracts for the multi-agent investigation (Chapter 92, PRD section 7).

AgentTask, EvidenceObject and AgentResult keep the PRD field names. Extra fields are
documented in docs/adr/ADR-001: `facts` on EvidenceObject (structured clause facts extracted by
rules), `max_actions` on AgentTask (action budget), `tool_schema_version` on AgentResult.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

TOOL_SCHEMA_VERSION = "1.0"

AgentType = Literal[
    "planner", "policy_clause", "endorsement", "document_examiner", "chronology",
    "verifier", "conflict_detector", "supervisor", "single_agent",
]
Peril = Literal["water_discharge", "flood", "sewer_backup", "theft", "fire", "unknown"]
Mode = Literal["multi_agent", "single_agent", "deterministic"]
Verdict = Literal["covered", "excluded", "needs_review", "insufficient_evidence"]
Ablation = Literal["verifier", "endorsement", "chronology", "document_examiner"]


class TaskStatus(str, Enum):
    succeeded = "succeeded"
    failed = "failed"
    timeout = "timeout"
    budget_exhausted = "budget_exhausted"
    cancelled = "cancelled"
    skipped = "skipped"


class RunStatus(str, Enum):
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"
    budget_exhausted = "budget_exhausted"
    deadline_exceeded = "deadline_exceeded"


class Locator(BaseModel):
    section: str = Field(min_length=1, max_length=120, examples=["I.A Coverage"])
    page: int = Field(ge=1, le=500, examples=[3])


class AgentTask(BaseModel):
    """Delegation unit created by the planner. The allowed tools must be a subset of the agent manifest."""

    task_id: str
    run_id: str
    agent_type: AgentType
    objective: str = Field(min_length=3, max_length=500)
    allowed_tools: list[str] = Field(default_factory=list)
    deadline: float = Field(description="Epoch seconds after which the task must not start or write.")
    retry_budget: int = Field(default=1, ge=0, le=3)
    max_cost: float = Field(default=0.02, ge=0)
    max_actions: int = Field(default=12, ge=1, le=50)
    input_evidence_ids: list[str] = Field(default_factory=list)
    claim_id: str
    search_terms: str = Field(default="", max_length=300)


class EvidenceObject(BaseModel):
    """One sentence-level observation with provenance. Specialists return these, never conclusions."""

    evidence_id: str
    claim_id: str
    source_id: str
    source_version: str
    locator: Locator
    quoted_text: str = Field(min_length=1, max_length=600)
    extraction_method: Literal["clause_rule", "date_rule", "amount_rule", "keyword_match"]
    confidence: float = Field(ge=0, le=1)
    access_scope: Literal["policy_docs", "claim_docs"]
    agent_id: str
    facts: dict[str, Any] = Field(default_factory=dict)
    doc_type: str = ""

    @field_validator("quoted_text")
    @classmethod
    def no_control_characters(cls, value: str) -> str:
        if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
            raise ValueError("quoted_text contains control characters")
        return value


class AgentResult(BaseModel):
    task_id: str
    run_id: str
    agent_id: str
    agent_type: AgentType
    status: TaskStatus
    evidence_ids: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    error_code: str | None = None
    duration_ms: int = Field(default=0, ge=0)
    cost: float = Field(default=0, ge=0)
    actions: int = Field(default=0, ge=0)
    attempts: int = Field(default=1, ge=0)
    tool_schema_version: str = TOOL_SCHEMA_VERSION


class Finding(BaseModel):
    finding_id: str
    claim_id: str
    peril: Peril
    verdict: Verdict
    statement: str
    evidence_ids: list[str]
    unverified: bool = False


class Conflict(BaseModel):
    conflict_id: str
    claim_id: str
    topic: str
    evidence_ids: list[str]
    description: str
    resolution: Literal["flagged_for_human_review"] = "flagged_for_human_review"


class RunMetrics(BaseModel):
    duration_ms: int = 0
    total_cost: float = 0
    tool_calls: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    tasks_skipped: int = 0
    evidence_count: int = 0
    duplicates_merged: int = 0
    rejected_evidence: int = 0
    quarantined_chunks: int = 0
    retries: int = 0


class InvestigationRequest(BaseModel):
    claim_id: str = Field(examples=["CLM-2601"])
    question: str = Field(min_length=5, max_length=500, examples=["Is this water loss covered under the policy?"])
    mode: Mode = "multi_agent"
    ablate: list[Ablation] = Field(default_factory=list, description="Turn off one component for ablation runs.")
    budget_cost: float = Field(default=0.10, ge=0, le=1, description="Run-level cost budget.")
    max_cost_per_task: float = Field(default=0.02, ge=0, le=0.5)
    deadline_seconds: int = Field(default=30, ge=1, le=120)
    wait: bool = Field(default=True, description="False returns 202 and runs in the background.")
    simulate_latency_ms: int = Field(default=0, ge=0, le=2000, description="Fault injection (dev only).")
    inject_transient_faults: dict[str, int] = Field(
        default_factory=dict, description="Fault injection (dev only): agent type -> transient failures to raise."
    )


class RunRecord(BaseModel):
    run_id: str
    claim_id: str
    mode: Mode
    status: RunStatus
    stop_reason: str | None = None
    requested_by: str
    question_sha256: str | None = None


class InvestigationResult(BaseModel):
    run_id: str
    claim_id: str
    mode: Mode
    status: RunStatus
    stop_reason: str | None
    verdict: Verdict
    summary: str
    findings: list[Finding]
    conflicts: list[Conflict]
    unresolved: list[str]
    evidence: list[EvidenceObject]
    tasks: list[AgentResult]
    metrics: RunMetrics
    review_status: str | None = None


class ReviewDecisionRequest(BaseModel):
    decision: Literal["accept_brief", "request_more_evidence", "reject_brief"]
    note: str = Field(default="", max_length=500)


class LoginRequest(BaseModel):
    user_id: str = Field(description="Demo identity id, for example an-patel", examples=["an-patel"])


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    subject_id: str
    display_name: str
    roles: list[str]
    claim_scope: list[str]
