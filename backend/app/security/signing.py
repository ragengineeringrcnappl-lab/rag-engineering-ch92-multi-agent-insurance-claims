"""HMAC signatures for approval records. The reviewer's decision is signed by the control plane,
so a stored approval cannot be altered without the key. Production should use an asymmetric key
held in Azure Key Vault so verifiers cannot mint approvals (see docs/adr/ADR-001).
"""

from __future__ import annotations

import hashlib
import hmac
import json

ALG = "HMAC-SHA256"
KID = "approval-hmac-2026-12"


class SignatureError(Exception):
    """Verification failed. The message never includes the key."""


def canonical_bytes(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def sign_record(record: dict, key: str) -> str:
    return hmac.new(key.encode("utf-8"), canonical_bytes(record), hashlib.sha256).hexdigest()


def verify_record(record: dict, signature: str, key: str) -> None:
    if not hmac.compare_digest(sign_record(record, key), signature):
        raise SignatureError("signature mismatch")
