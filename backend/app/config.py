"""Runtime configuration, loaded from environment variables (12-factor style).

Every secret has a development default so `docker compose up` works out of the box.
`validate()` refuses those defaults when ENVIRONMENT=production.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEV_SECRET_MARKER = "change-me"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    service_name: str
    environment: str
    database_url: str
    identity_secret: str
    decision_signing_key: str
    embedding_model_id: str
    embedding_dimensions: int
    corpus_path: str
    identity_fixture_path: str
    ingest_on_start: bool
    demo_identity_enabled: bool
    allow_fault_injection: bool
    default_budget_cost: float
    default_deadline_seconds: int

    def validate(self) -> None:
        if self.environment != "production":
            return
        for name, value in (
            ("IDENTITY_SECRET", self.identity_secret),
            ("DECISION_SIGNING_KEY", self.decision_signing_key),
        ):
            if value == DEV_SECRET_MARKER or len(value) < 32:
                raise RuntimeError(f"{name} must be a strong secret (32+ chars) in production")
        if self.demo_identity_enabled:
            raise RuntimeError("DEMO_IDENTITY_ENABLED must be false in production")
        if self.allow_fault_injection:
            raise RuntimeError("ALLOW_FAULT_INJECTION must be false in production")


def load_settings() -> Settings:
    settings = Settings(
        service_name=os.getenv("SERVICE_NAME", "data-plane"),
        environment=os.getenv("ENVIRONMENT", "development"),
        database_url=os.getenv("DATABASE_URL", "postgresql://claims:claims@localhost:5432/claims_investigation"),
        identity_secret=os.getenv("IDENTITY_SECRET", DEV_SECRET_MARKER),
        decision_signing_key=os.getenv("DECISION_SIGNING_KEY", DEV_SECRET_MARKER),
        embedding_model_id=os.getenv("EMBEDDING_MODEL_ID", "local-hash-1536"),
        embedding_dimensions=int(os.getenv("EMBEDDING_DIMENSIONS", "1536")),
        corpus_path=os.getenv("CORPUS_PATH", "/app/data/fixtures/claims_corpus.json"),
        identity_fixture_path=os.getenv("IDENTITY_FIXTURE_PATH", "/app/data/fixtures/identities.json"),
        ingest_on_start=_env_bool("INGEST_ON_START", False),
        demo_identity_enabled=_env_bool("DEMO_IDENTITY_ENABLED", True),
        allow_fault_injection=_env_bool("ALLOW_FAULT_INJECTION", True),
        default_budget_cost=float(os.getenv("DEFAULT_BUDGET_COST", "0.10")),
        default_deadline_seconds=int(os.getenv("DEFAULT_DEADLINE_SECONDS", "30")),
    )
    settings.validate()
    return settings
