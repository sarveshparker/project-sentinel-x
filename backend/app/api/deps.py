"""Server-side authorisation. The browser can never authorise recovery on its own:
every state-changing operator call must carry a valid operator key, checked here."""
from __future__ import annotations

import hmac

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


def require_operator(request: Request, x_operator_key: str | None = Header(default=None)) -> str:
    if not settings.operator_api_key:
        raise HTTPException(503, "operator actions disabled: OPERATOR_API_KEY is not configured on the server")
    if not x_operator_key or not hmac.compare_digest(x_operator_key, settings.operator_api_key):
        with unit_of_work() as db:
            audit(db, f"ip:{_client(request)}", "operator_auth", request.url.path, "denied", "invalid operator key")
        raise HTTPException(401, "invalid or missing operator key")
    return "operator"


def require_agent(request: Request, authorization: str | None = Header(default=None)) -> str:
    if not settings.agent_token:
        raise HTTPException(503, "agent channel disabled: AGENT_TOKEN is not configured on the server")
    token = authorization.removeprefix("Bearer ").strip() if authorization else ""
    if not token or not hmac.compare_digest(token, settings.agent_token):
        with unit_of_work() as db:
            audit(db, f"ip:{_client(request)}", "agent_auth", request.url.path, "denied", "invalid agent token")
        raise HTTPException(401, "invalid agent token")
    return "agent"
