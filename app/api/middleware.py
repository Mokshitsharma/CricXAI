"""HTTP hardening: rate limiting, request-size cap, security headers.

All three are plain ASGI/Starlette pieces with no external store, so the API
stays a single stateless process (see docs/adr/0004-rate-limiting-in-process.md
for why the limiter is per instance rather than in Redis).
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# ---------------------------------------------------------------------------
# Token-bucket rate limiter
# ---------------------------------------------------------------------------

class TokenBucketLimiter:
    """Per-key token buckets: ``rate`` tokens/s refill, ``burst`` capacity.

    Keys are evicted LRU beyond ``max_keys`` so a flood of spoofed IPs cannot
    grow memory without bound.
    """

    def __init__(self, rate: float, burst: float, max_keys: int = 50_000,
                 clock: Callable[[], float] = time.monotonic):
        self.rate = rate
        self.burst = burst
        self.max_keys = max_keys
        self._clock = clock
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()
        self._lock = threading.Lock()
        self.rejected = 0

    def take(self, key: str, cost: float = 1.0) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)``."""
        now = self._clock()
        with self._lock:
            tokens, last = self._buckets.get(key, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= cost:
                self._buckets[key] = (tokens - cost, now)
                self._buckets.move_to_end(key)
                allowed, retry = True, 0.0
            else:
                self._buckets[key] = (tokens, now)
                self.rejected += 1
                allowed = False
                retry = (cost - tokens) / self.rate if self.rate > 0 else 60.0
            while len(self._buckets) > self.max_keys:
                self._buckets.popitem(last=False)
        return allowed, retry


# Expensive routes (model scoring + SHAP) get the strict bucket.
EXPENSIVE_PREFIXES = ("/v1/recommendation", "/v1/grid", "/v1/predict", "/v1/batch",
                      "/v1/monitoring/drift")


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app
        self.enabled = os.environ.get("CRICXAI_RATE_LIMIT", "1").lower() not in ("0", "false")
        self.trust_proxy = os.environ.get("CRICXAI_TRUST_PROXY", "0").lower() in ("1", "true")
        self.cheap = TokenBucketLimiter(
            _env_float("CRICXAI_RATE_LIMIT_RPS", 20.0), _env_float("CRICXAI_RATE_LIMIT_BURST", 60.0))
        self.expensive = TokenBucketLimiter(
            _env_float("CRICXAI_RATE_LIMIT_EXPENSIVE_RPS", 5.0),
            _env_float("CRICXAI_RATE_LIMIT_EXPENSIVE_BURST", 20.0))

    def client_key(self, scope: Scope) -> str:
        if self.trust_proxy:
            for name, value in scope.get("headers", []):
                if name == b"x-forwarded-for":
                    # The load balancer appends the real client IP as the last hop.
                    return value.decode("latin-1").split(",")[-1].strip()
        client = scope.get("client")
        return client[0] if client else "unknown"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if not self.enabled or scope["type"] != "http" or not (
            path.startswith("/v1/") or path == "/metrics"
        ):
            await self.app(scope, receive, send)
            return
        limiter = self.expensive if path.startswith(EXPENSIVE_PREFIXES) else self.cheap
        allowed, retry = limiter.take(self.client_key(scope))
        if not allowed:
            response = JSONResponse(
                status_code=429,
                content={"error": {"code": "rate_limited",
                                   "message": "Too many requests; retry later."}},
                headers={"Retry-After": str(max(1, math.ceil(retry)))},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def stats(self) -> dict:
        return {"enabled": self.enabled,
                "rejected_cheap": self.cheap.rejected,
                "rejected_expensive": self.expensive.rejected}


# ---------------------------------------------------------------------------
# Request body size cap
# ---------------------------------------------------------------------------

class BodySizeLimitMiddleware:
    """413 when the body exceeds ``max_bytes`` (Content-Length or streamed)."""

    def __init__(self, app: ASGIApp, max_bytes: int | None = None):
        self.app = app
        self.max_bytes = int(max_bytes or os.environ.get("CRICXAI_MAX_BODY_BYTES", 262_144))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    too_big = int(value) > self.max_bytes
                except ValueError:
                    too_big = True
                if too_big:
                    await self._reject(scope, receive, send)
                    return

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not started:
                await self._reject(scope, receive, send)

    async def _reject(self, scope, receive, send) -> None:
        response = JSONResponse(
            status_code=413,
            content={"error": {"code": "payload_too_large",
                               "message": f"Request body exceeds {self.max_bytes} bytes."}},
        )
        await response(scope, receive, send)


class _BodyTooLarge(Exception):
    pass


# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# JSON API responses can have the strictest CSP; the HTML console and /docs load
# inline scripts and CDN assets, so they only get the generic headers.
API_CSP = "default-src 'none'; frame-ancestors 'none'"


def apply_security_headers(path: str, headers) -> None:
    for k, v in SECURITY_HEADERS.items():
        headers.setdefault(k, v)
    if path.startswith("/v1/") or path in ("/healthz", "/readyz", "/metrics"):
        headers.setdefault("Content-Security-Policy", API_CSP)
        headers.setdefault("Cache-Control", "no-store")
