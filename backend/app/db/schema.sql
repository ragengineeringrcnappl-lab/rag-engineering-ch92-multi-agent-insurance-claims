-- Chapter 92 schema. Idempotent: safe to run on every deploy (see app/db/migrate.py).
-- Four schemas keep ownership clear: claims (corpus and vectors), runs (investigations and shared state),
-- audit (append-only evidence of who did what).

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS claims;
CREATE SCHEMA IF NOT EXISTS runs;
CREATE SCHEMA IF NOT EXISTS audit;

-- ---------- claims: policies, claims and documents --------------------------
CREATE TABLE IF NOT EXISTS claims.policies (
    policy_id   TEXT PRIMARY KEY,
    product     TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('active', 'expired')),
    valid_from  DATE NOT NULL,
    valid_to    DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS claims.claims (
    claim_id          TEXT PRIMARY KEY,
    policy_id         TEXT NOT NULL REFERENCES claims.policies(policy_id),
    claimant_ref      TEXT NOT NULL,
    loss_date         DATE NOT NULL,
    reported_date     DATE NOT NULL,
    loss_type         TEXT NOT NULL CHECK (loss_type IN ('water_discharge', 'flood', 'sewer_backup', 'theft', 'fire')),
    loss_description  TEXT NOT NULL,
    amount_claimed    NUMERIC(12, 2) NOT NULL CHECK (amount_claimed >= 0),
    assigned_analyst  TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('open', 'closed'))
);

CREATE TABLE IF NOT EXISTS claims.documents (
    doc_id            TEXT PRIMARY KEY,
    policy_id         TEXT NOT NULL REFERENCES claims.policies(policy_id),
    claim_id          TEXT REFERENCES claims.claims(claim_id),
    doc_type          TEXT NOT NULL,
    title             TEXT NOT NULL,
    source_version    TEXT NOT NULL,
    sha256            TEXT NOT NULL,
    access_scope      TEXT NOT NULL CHECK (access_scope IN ('policy_docs', 'claim_docs')),
    embedding_model   TEXT NOT NULL,
    chunk_count       INT NOT NULL,
    quarantined_count INT NOT NULL DEFAULT 0,
    ingested_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Dimension 1536 = text-embedding-3-large with `dimensions=1536` (pgvector HNSW limit is 2000).
CREATE TABLE IF NOT EXISTS claims.chunks (
    id                BIGSERIAL PRIMARY KEY,
    doc_id            TEXT NOT NULL REFERENCES claims.documents(doc_id) ON DELETE CASCADE,
    chunk_index       INT NOT NULL,
    section           TEXT NOT NULL,
    page              INT NOT NULL,
    policy_id         TEXT NOT NULL,
    claim_id          TEXT,
    doc_type          TEXT NOT NULL,
    access_scope      TEXT NOT NULL,
    source_version    TEXT NOT NULL,
    content           TEXT NOT NULL,
    quarantined       BOOLEAN NOT NULL DEFAULT false,
    quarantine_reasons TEXT[] NOT NULL DEFAULT '{}',
    embedding         vector(1536) NOT NULL,
    embedding_model   TEXT NOT NULL,
    UNIQUE (doc_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS chunks_scope_idx ON claims.chunks (policy_id, claim_id, doc_type);
CREATE INDEX IF NOT EXISTS chunks_locator_idx ON claims.chunks (doc_id, section, page);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON claims.chunks USING hnsw (embedding vector_cosine_ops);

-- ---------- runs: investigations, shared state, reviews and approvals --------
CREATE TABLE IF NOT EXISTS runs.investigation_runs (
    run_id            TEXT PRIMARY KEY,
    claim_id          TEXT NOT NULL REFERENCES claims.claims(claim_id),
    requested_by      TEXT NOT NULL,
    mode              TEXT NOT NULL CHECK (mode IN ('multi_agent', 'single_agent', 'deterministic')),
    question_sha256   TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed', 'cancelled',
                                                      'budget_exhausted', 'deadline_exceeded')),
    stop_reason       TEXT,
    cancel_requested  BOOLEAN NOT NULL DEFAULT false,
    config            JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_cost        NUMERIC(10, 6) NOT NULL DEFAULT 0,
    duration_ms       INT,
    result            JSONB,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at       TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS runs_created_idx ON runs.investigation_runs (created_at DESC);

-- Shared state is an event log. Observations are never updated or deleted.
CREATE TABLE IF NOT EXISTS runs.state_events (
    id              BIGSERIAL PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES runs.investigation_runs(run_id),
    seq             INT NOT NULL,
    agent_id        TEXT NOT NULL,
    kind            TEXT NOT NULL,
    payload         JSONB NOT NULL,
    schema_version  TEXT NOT NULL,
    event_time      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (run_id, seq)
);

CREATE TABLE IF NOT EXISTS runs.reviews (
    run_id      TEXT PRIMARY KEY REFERENCES runs.investigation_runs(run_id),
    claim_id    TEXT NOT NULL REFERENCES claims.claims(claim_id),
    status      TEXT NOT NULL CHECK (status IN ('pending', 'accept_brief', 'request_more_evidence', 'reject_brief')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS runs.approvals (
    approval_id  BIGSERIAL PRIMARY KEY,
    run_id       TEXT NOT NULL REFERENCES runs.investigation_runs(run_id),
    reviewer_id  TEXT NOT NULL,
    decision     TEXT NOT NULL CHECK (decision IN ('accept_brief', 'request_more_evidence', 'reject_brief')),
    note         TEXT NOT NULL DEFAULT '',
    signature    TEXT NOT NULL,
    record       JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------- audit (append-only evidence) -----------------------------------
CREATE TABLE IF NOT EXISTS audit.events (
    id                BIGSERIAL PRIMARY KEY,
    request_id        TEXT NOT NULL,
    run_id            TEXT,
    subject_id        TEXT,
    service_identity  TEXT NOT NULL,
    agent_id          TEXT,
    tool              TEXT,
    resource          TEXT NOT NULL,
    action            TEXT NOT NULL,
    decision          TEXT NOT NULL,
    reason_code       TEXT,
    question_sha256   TEXT,
    event_time        TIMESTAMPTZ NOT NULL DEFAULT now(),
    detail            JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE OR REPLACE FUNCTION audit.reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'append-only table: % is not allowed', TG_OP;
END;
$$;

DROP TRIGGER IF EXISTS audit_append_only ON audit.events;
CREATE TRIGGER audit_append_only
    BEFORE UPDATE OR DELETE ON audit.events
    FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation();

DROP TRIGGER IF EXISTS state_events_append_only ON runs.state_events;
CREATE TRIGGER state_events_append_only
    BEFORE UPDATE OR DELETE ON runs.state_events
    FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation();

DROP TRIGGER IF EXISTS approvals_append_only ON runs.approvals;
CREATE TRIGGER approvals_append_only
    BEFORE UPDATE OR DELETE ON runs.approvals
    FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation();
