"""In-process token-bucket rate limiting.

Scope and honesty
-----------------
This is a **per-process** limiter. It protects a single API instance from a
single client hammering it, which is the failure mode that actually takes a
small deployment down. It is *not* a distributed limiter: with N replicas a
client gets roughly N times the configured budget. For a paper-trading system
that is an acceptable trade-off, and it is stated here rather than implied.

If the deployment grows past a couple of replicas, move the bucket to Redis
(``INCR`` + ``EXPIRE``) behind the same ``RateLimiter`` interface.

Design
------
* Token bucket per (bucket-name, client-key).
* Two buckets: a general one for all traffic and a much stricter one for
  credential endpoints, so password guessing is throttled independently of
  normal reads.
* ``Retry-After`` is returned on rejection so well-behaved clients back off.
* Buckets are swept lazily so memory cannot grow without bound.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings

# Endpoints that must be throttled harder than the rest.
AUTH_PATHS = frozenset(
    {
        "/api/v1/auth/login",
        "/api/v1/auth/register",
        "/api/v1/auth/refresh",
    }
)


@dataclass
class _Bucket:
    tokens: float
    updated_at: float = field(default_factory=time.monotonic)


class RateLimiter:
    """Thread-safe token-bucket store."""

    def __init__(self, *, capacity: int, refill_per_second: float) -> None:
        self.capacity = float(capacity)
        self.refill_per_second = refill_per_second
        self._buckets: dict[tuple[str, str], _Bucket] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def _sweep(self, now: float) -> None:
        """Drop buckets that have been idle long enough to be full again."""
        if now - self._last_sweep < 60:
            return
        self._last_sweep = now
        idle_limit = self.capacity / self.refill_per_second if self.refill_per_second else 60
        stale = [
            key
            for key, bucket in self._buckets.items()
            if now - bucket.updated_at > max(idle_limit, 60)
        ]
        for key in stale:
            self._buckets.pop(key, None)

    def consume(self, bucket: str, key: str, *, cost: float = 1.0) -> tuple[bool, float]:
        """Take ``cost`` tokens. Returns ``(allowed, retry_after_seconds)``."""
        now = time.monotonic()
        with self._lock:
            self._sweep(now)
            entry = self._buckets.get((bucket, key))
            if entry is None:
                entry = _Bucket(tokens=self.capacity)
                self._buckets[(bucket, key)] = entry

            elapsed = now - entry.updated_at
            entry.tokens = min(self.capacity, entry.tokens + elapsed * self.refill_per_second)
            entry.updated_at = now

            if entry.tokens >= cost:
                entry.tokens -= cost
                return True, 0.0

            deficit = cost - entry.tokens
            retry_after = deficit / self.refill_per_second if self.refill_per_second else 60.0
            return False, max(1.0, math.ceil(retry_after))


def client_identity(request: Request) -> str:
    """Best-effort client key.

    ``X-Forwarded-For`` is only trusted when the deployment declares how many
    proxies sit in front of the app; otherwise a client could spoof the header
    and get a fresh bucket per request.
    """
    if settings.trusted_proxy_count > 0:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            hops = [h.strip() for h in forwarded.split(",") if h.strip()]
            if hops:
                index = max(0, len(hops) - settings.trusted_proxy_count)
                return hops[index]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Apply the general and credential buckets to every request."""

    def __init__(self, app) -> None:  # noqa: ANN001
        super().__init__(app)
        self.general = RateLimiter(
            capacity=settings.rate_limit_requests_per_minute + settings.rate_limit_burst,
            refill_per_second=settings.rate_limit_requests_per_minute / 60.0,
        )
        self.auth = RateLimiter(
            capacity=settings.rate_limit_auth_requests_per_minute,
            refill_per_second=settings.rate_limit_auth_requests_per_minute / 60.0,
        )

    async def dispatch(self, request: Request, call_next):  # noqa: ANN001, ANN201
        if not settings.rate_limit_enabled:
            return await call_next(request)

        # Health probes must never be throttled: a throttled liveness check
        # would make the platform kill a healthy container.
        path = request.url.path
        if path.startswith("/api/v1/health") or path == "/":
            return await call_next(request)

        key = client_identity(request)

        allowed, retry_after = self.general.consume("general", key)
        if not allowed:
            return _too_many(retry_after, "rate limit exceeded")

        if path in AUTH_PATHS:
            allowed, retry_after = self.auth.consume("auth", key)
            if not allowed:
                return _too_many(retry_after, "too many authentication attempts")

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(settings.rate_limit_requests_per_minute)
        return response


def _too_many(retry_after: float, detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": detail, "retry_after_seconds": int(retry_after), "simulated": True},
        headers={"Retry-After": str(int(retry_after))},
    )
