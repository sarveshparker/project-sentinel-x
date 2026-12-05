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


# SEC-006 / SEC-008: brute-force and flood protection. At most 10 failed credential checks per minute per client IP,
# counted separately for the operator key and the agent token. Only FAILURES count and only failures are throttled:
# a request carrying the correct secret is always accepted, so someone sharing the operator's IP (venue Wi-Fi, NAT)
# cannot lock the real operator or agent out by spamming bad guesses. This is safe because both secrets are long
# random values (Render generateValue / secrets.token_urlsafe): the limiter exists to cap noise and audit-log growth,
# not to make a guessable key safe. Once an IP is over the limit its further failures are rejected with 429 and are
# NOT written to the audit log, so an unauthenticated client cannot grow the database without bound.
failed_auth_limiter = RateLimiter(10)
failed_agent_limiter = RateLimiter(10)


def _too_many(retry_after: int, what: str = "operator-key") -> HTTPException:
    return HTTPException(429, f"too many {what} attempts; try again later",
                         headers={"Retry-After": str(retry_after)})


def _matches(given: str | None, secret: str) -> bool:
    return bool(given) and hmac.compare_digest(given.encode(), secret.encode())


def require_operator(request: Request, x_operator_key: str | None = Header(default=None)) -> str:
    if not settings.operator_api_key:
        raise HTTPException(503, "operator actions disabled: OPERATOR_API_KEY is not configured on the server")
    if _matches(x_operator_key, settings.operator_api_key):
        return "operator"
    ip = _client(request)
    wait = failed_auth_limiter.retry_after(ip)
    if wait:
        raise _too_many(wait)
    failed_auth_limiter.hit(ip)
    with unit_of_work() as db:
        audit(db, f"ip:{ip}", "operator_auth", request.url.path, "denied", "invalid operator key")
    raise HTTPException(401, "invalid or missing operator key")


def require_agent(request: Request, authorization: str | None = Header(default=None)) -> str:
    if not settings.agent_token:
        raise HTTPException(503, "agent channel disabled: AGENT_TOKEN is not configured on the server")
    token = authorization.removeprefix("Bearer ").strip() if authorization else ""
    if _matches(token, settings.agent_token):
        return "agent"
    ip = _client(request)
    wait = failed_agent_limiter.retry_after(ip)
    if wait:
        raise _too_many(wait, "agent-token")
    failed_agent_limiter.hit(ip)
    with unit_of_work() as db:
        audit(db, f"ip:{ip}", "agent_auth", request.url.path, "denied", "invalid agent token")
    raise HTTPException(401, "invalid agent token")
