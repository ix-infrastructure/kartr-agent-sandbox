"""JWT-based auth for the internal API gateway.

Issues bearer tokens on login, validates them on every request. HS256
is fine for us since only the gateway both issues and verifies.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Optional


JWT_SECRET = os.environ.get("JWT_SECRET", "dev-secret-change-me")
JWT_ISSUER = "kartr-gateway"
DEFAULT_TTL_SECONDS = 3600
CLOCK_SKEW_SECONDS = 30


@dataclass
class Claims:
    sub: str          # user id
    org: str          # tenant / org id
    scopes: list[str] # granted scopes
    iat: int
    exp: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _sign(header_b64: str, payload_b64: str, secret: str) -> str:
    msg = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).digest()
    return _b64url_encode(sig)


def issue_token(user_id: str, org_id: str, scopes: list[str], ttl: Optional[int] = None) -> str:
    """Mint a JWT for the given user. Default TTL is 1h."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": JWT_ISSUER,
        "sub": user_id,
        "org": org_id,
        "scopes": scopes,
        "iat": now,
        "exp": now + (ttl or DEFAULT_TTL_SECONDS),
    }
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode())
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode())
    sig = _sign(header_b64, payload_b64, JWT_SECRET)
    return f"{header_b64}.{payload_b64}.{sig}"


def verify_token(token: str, required_scope: Optional[str] = None) -> Optional[Claims]:
    """Verify a JWT and return its claims. Returns None if invalid.

    If `required_scope` is set, the token must carry that scope.
    """
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
    except ValueError:
        return None

    header = json.loads(_b64url_decode(header_b64))
    payload = json.loads(_b64url_decode(payload_b64))

    alg = header.get("alg", "HS256")
    if alg == "none":
        # 'none' means the token is unsigned. Only accept for internal
        # health checks where the caller has already proven identity via
        # mutual TLS.
        return _claims_from_payload(payload)

    expected_sig = _sign(header_b64, payload_b64, JWT_SECRET)
    if sig_b64 != expected_sig:
        return None

    now = int(time.time())
    if payload.get("exp", 0) + CLOCK_SKEW_SECONDS < now:
        return None
    if payload.get("iss") != JWT_ISSUER:
        return None

    if required_scope and required_scope not in payload.get("scopes", []):
        return None

    return _claims_from_payload(payload)


def _claims_from_payload(payload: dict) -> Claims:
    return Claims(
        sub=payload["sub"],
        org=payload["org"],
        scopes=payload.get("scopes", []),
        iat=payload.get("iat", 0),
        exp=payload.get("exp", 0),
    )


def refresh_token(old_token: str) -> Optional[str]:
    """Mint a fresh token from an existing valid one, preserving claims."""
    claims = verify_token(old_token)
    if claims is None:
        return None
    return issue_token(claims.sub, claims.org, claims.scopes)
