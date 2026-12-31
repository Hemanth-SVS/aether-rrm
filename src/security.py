"""
Authentication, RBAC, rate limiting, security headers, and privacy helpers.

Defaults safely:
- When ``RRM_ENV=production``: authentication is ALWAYS enforced unless tokens are
  explicitly provided; dev bypass is ignored in production.
- In local development (``RRM_ENV!=production``): ``RRM_DEV_AUTH_BYPASS=true``
  allows smooth local demos and dashboard browsing, while still supporting full
  JWT/API-key verification when clients send ``Authorization: Bearer ...`` or
  ``X-API-Key: ...``.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Deque, Dict, Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ROLE_RANK: Dict[str, int] = {"viewer": 1, "operator": 2, "admin": 3}

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str
    auth_method: str


def _env_is_production() -> bool:
    return os.getenv("RRM_ENV", "development").strip().lower() == "production"


def _dev_bypass_enabled() -> bool:
    if _env_is_production():
        return False
    return os.getenv("RRM_DEV_AUTH_BYPASS", "true").strip().lower() == "true"


def _jwt_secret() -> str:
    secret = os.getenv("RRM_JWT_SECRET")
    if secret and secret.strip():
        return secret
    if _env_is_production():
        raise RuntimeError("RRM_JWT_SECRET must be set in production mode")
    return "dev-only-local-rrm-secret-change-in-production"


def create_access_token(subject: str, role: str = "viewer", expires_minutes: int = 120) -> str:
    if role not in ROLE_RANK:
        raise ValueError(f"Unknown role: {role}")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm="HS256")


def _api_keys_map() -> Dict[str, Principal]:
    """Read optional hashed/plain API keys from environment variables."""
    mapping: Dict[str, Principal] = {}
    for env_name, role in (
        ("RRM_VIEWER_API_KEY", "viewer"),
        ("RRM_OPERATOR_API_KEY", "operator"),
        ("RRM_ADMIN_API_KEY", "admin"),
    ):
        val = os.getenv(env_name, "").strip()
        if val:
            mapping[val] = Principal(subject=f"apikey:{role}", role=role, auth_method="api_key")
    return mapping


def get_current_principal(
    request: Request,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> Principal:
    # 1. Bearer JWT
    if creds is not None and creds.credentials:
        try:
            decoded = jwt.decode(creds.credentials, _jwt_secret(), algorithms=["HS256"])
            role = str(decoded.get("role", "viewer"))
            if role not in ROLE_RANK:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token role")
            return Principal(subject=str(decoded.get("sub", "jwt-user")), role=role, auth_method="jwt")
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid or expired bearer token: {exc}",
            )

    # 2. X-API-Key header
    api_key = request.headers.get("X-API-Key", "").strip()
    if api_key:
        for configured, principal in _api_keys_map().items():
            if hmac.compare_digest(api_key, configured):
                return principal
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    # 3. Local development bypass (strictly disabled in production)
    if _dev_bypass_enabled():
        return Principal(subject="local-dev", role="admin", auth_method="dev_bypass")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required (provide Bearer JWT or X-API-Key)",
    )


def require_role(minimum_role: str) -> Callable[..., Principal]:
    min_rank = ROLE_RANK[minimum_role]

    def _checker(principal: Principal = Depends(get_current_principal)) -> Principal:
        if ROLE_RANK.get(principal.role, 0) < min_rank:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{principal.role}' lacks required permission '{minimum_role}'",
            )
        return principal

    return _checker


def hash_client_id(raw_identifier: str) -> str:
    """Privacy-preserving HMAC-SHA256 pseudonymization for client identifiers."""
    salt = os.getenv("RRM_PRIVACY_SALT", "rrm-local-ephemeral-salt").encode("utf-8")
    digest = hmac.new(salt, raw_identifier.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"cli_{digest[:12]}"


def rtt_distance_bin(distance_m: float) -> str:
    """Privacy-preserving coarse 802.11mc RTT bin label."""
    if distance_m < 5.0:
        return "0-5m"
    if distance_m < 12.0:
        return "5-12m"
    if distance_m < 22.0:
        return "12-22m"
    return "22m+"


class SlidingWindowRateLimiter:
    """Lightweight thread-safe per-key sliding-window rate limiter."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


mutation_rate_limiter = SlidingWindowRateLimiter(
    max_requests=int(os.getenv("RRM_MUTATION_RATE_LIMIT", "60")),
    window_seconds=60,
)
