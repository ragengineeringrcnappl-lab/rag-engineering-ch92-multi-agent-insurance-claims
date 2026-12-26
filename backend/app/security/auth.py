"""Bearer-token authentication and role checks shared by both services."""

from __future__ import annotations

from fastapi import HTTPException, status

from app.security.tokens import TokenError, verify_token

ROLE_ANALYST = "claims_analyst"
ROLE_PROFESSIONAL = "claims_professional"
ROLE_OPERATOR = "platform_operator"
ROLE_AUDITOR = "compliance_auditor"


def bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    return authorization[len("Bearer "):]


def identity_from_header(authorization: str | None, secret: str) -> dict:
    try:
        return verify_token(bearer(authorization), secret)
    except TokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


def require_role(identity: dict, *roles: str) -> None:
    if not any(role in identity.get("roles", []) for role in roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"one of the roles {', '.join(roles)} is required")


def can_see_claim(identity: dict, claim_id: str) -> bool:
    if ROLE_PROFESSIONAL in identity.get("roles", []) or ROLE_AUDITOR in identity.get("roles", []):
        return True
    return claim_id in identity.get("claim_scope", [])
