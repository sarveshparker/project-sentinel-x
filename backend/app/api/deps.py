"""Server-side authorisation. The browser can never authorise recovery on its own:
every state-changing operator call must carry a valid operator key, checked here."""
from __future__ import annotations

import hmac
import math
import threading
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request

from app.config import settings
from app.database import unit_of_work
from app.incidents.service import audit


def _client(request: Request) -> str:
    """Client IP for the audit log. Prefer the edge proxy's own header (CLIENT_IP_HEADER, default on Render:
    CF-Connecting-IP). Otherwise the right-most X-Forwarded-For entry, which a single reverse proxy appends;
    entries to its left are client-supplied and can be forged."""
    edge = request.headers.get(settings.client_ip_header) if settings.client_ip_header else None
    if edge and edge.strip():
        return edge.strip()[:60]
    fwd = request.headers.get("x-forwarded-for")
    return (fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else "unknown"))[:60]


class RateLimiter:
    """Small in-memory sliding-window limiter, keyed per client IP (one process; resets on restart)."""

    def __init__(self, limit: int, window_s: float = 60.0):
        self.limit, self.window_s = limit, window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, t: float) -> deque[float]:
        q = self._hits[key]
        while q and q[0] <= t - self.window_s:
            q.popleft()
        return q

    def retry_after(self, key: str) -> int:
        """Seconds until `key` may try again; 0 when it is under the limit."""
        with self._lock:
            t = time.monotonic()
            q = self._prune(key, t)
            if len(q) < self.limit:
                return 0
            return max(1, math.ceil(q[0] + self.window_s - t))

    def hit(self, key: str) -> None:
        with self._lock:
            self._prune(key, time.monotonic()).append(time.monotonic())

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# SEC-006: brute-force protection for the operator key. 10 sign-in checks per minute per IP on /api/auth/verify,
# and 10 failed operator-key checks per minute per IP on any operator endpoint.
verify_limiter = RateLimiter(10)
failed_auth_limiter = RateLimiter(10)


def _too_many(retry_after: int) -> HTTPException:
    return HTTPException(429, "too many operator-key attempts; try again later",
                         headers={"Retry-After": str(retry_after)})


def require_operator(request: Request, x_operator_key: str | None = Header(default=None)) -> str:
    if not settings.operator_api_key:
        raise HTTPException(503, "operator actions disabled: OPERATOR_API_KEY is not configured on the server")
    ip = _client(request)
    wait = failed_auth_limiter.retry_after(ip)
    if wait:
        raise _too_many(wait)
    if not x_operator_key or not hmac.compare_digest(x_operator_key, settings.operator_api_key):
        failed_auth_limiter.hit(ip)
        with unit_of_work() as db:
            audit(db, f"ip:{ip}", "operator_auth", request.url.path, "denied", "invalid operator key")
        raise HTTPException(401, "invalid or missing operator key")
    return "operator"


def limit_verify(request: Request) -> None:
    """Rate limit for the sign-in check itself (counted whether the key is right or wrong)."""
    ip = _client(request)
    wait = verify_limiter.retry_after(ip)
    if wait:
        raise _too_many(wait)
    verify_limiter.hit(ip)


def require_agent(request: Request, authorization: str | None = Header(default=None)) -> str:
    if not settings.agent_token:
        raise HTTPException(503, "agent channel disabled: AGENT_TOKEN is not configured on the server")
    token = authorization.removeprefix("Bearer ").strip() if authorization else ""
    if not token or not hmac.compare_digest(token, settings.agent_token):
        with unit_of_work() as db:
            audit(db, f"ip:{_client(request)}", "agent_auth", request.url.path, "denied", "invalid agent token")
        raise HTTPException(401, "invalid agent token")
    return "agent"
