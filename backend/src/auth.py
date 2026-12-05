"""HMAC-SHA256 bearer token authentication and actor context (AUD-02)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from fastapi import HTTPException


@dataclass(frozen=True)
class AuthActor:
    """Verified authenticated actor bound to a store and role."""

    actor_id: str
    store_id: str
    role: str = "store_manager"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def create_access_token(
    *,
    actor_id: str,
    store_id: str,
    secret: str,
    role: str = "store_manager",
    ttl_seconds: int = 3600,
) -> str:
    """Issue a signed HMAC-SHA256 bearer token."""
    now = int(time.time())
    payload = {
        "sub": actor_id,
        "store_id": store_id,
        "role": role,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_access_token(token: str, secret: str) -> AuthActor:
    """Verify signature and expiry of a bearer token; raise 401 on any failure."""
    parts = token.split(".")
    if len(parts) != 2:
        raise HTTPException(status_code=401, detail="Invalid authentication token")
    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed authentication token") from exc
    if not hmac.compare_digest(expected_sig, provided_sig):
        raise HTTPException(status_code=401, detail="Invalid authentication token signature")
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed authentication token payload") from exc
    exp = payload.get("exp")
    sub = payload.get("sub")
    store_id = payload.get("store_id")
    role = payload.get("role", "store_manager")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise HTTPException(status_code=401, detail="Authentication token expired")
    if not isinstance(sub, str) or not sub or not isinstance(store_id, str) or not store_id:
        raise HTTPException(status_code=401, detail="Incomplete authentication token claims")
    return AuthActor(actor_id=sub, store_id=store_id, role=str(role))

