"""PROJECT SENTINEL X — control plane entry point.

Run locally:   uvicorn app.main:app --reload --port 8000     (from backend/)
On Render:     uvicorn app.main:app --host 0.0.0.0 --port $PORT
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from app.ai.investigator import start_investigation
from app.api.fixora import router as fixora_router
from app.api.routes import VERSION, router
from app.config import settings
from app.database import init_db, unit_of_work
from app.database.models import Incident
from app.incidents.service import timeline
from app.monitoring.ingest import supervisor_tick

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("sentinel")


async def supervisor_loop() -> None:
    while True:
        try:
            for incident_id in await asyncio.to_thread(supervisor_tick):
                start_investigation(incident_id, "re-investigation after failed recovery")
        except Exception:
            log.exception("supervisor tick failed")
        await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with unit_of_work() as db:
        for inc in db.scalars(select(Incident).where(Incident.status == "investigating")):
            inc.status = "open"  # an investigation was interrupted by a restart
        timeline(db, None, "control_plane_started", "system", f"CODE HIRA control plane v{VERSION} started")
    missing = [n for n, v in (("OPERATOR_API_KEY", settings.operator_api_key), ("AGENT_TOKEN", settings.agent_token),
                              ("GEMINI_API_KEY", settings.gemini_api_key),
                              ("ANTHROPIC_API_KEY", settings.anthropic_api_key)) if not v]
    if missing:
        log.warning("Not configured: %s (related features fail closed / use fallback)", ", ".join(missing))
    task = asyncio.create_task(supervisor_loop())
    yield
    task.cancel()


app = FastAPI(
    title="PROJECT SENTINEL X — Control Plane",
    version=VERSION,
    description="Autonomous AI Site Reliability Engineer: detect → investigate → diagnose → recommend → "
                "approve → execute → verify → record.",
    lifespan=lifespan,
    # SEC-003: no interactive docs or schema in production (docs/API.md is the reference there).
    docs_url=None if settings.environment == "production" else "/docs",
    redoc_url=None if settings.environment == "production" else "/redoc",
    openapi_url=None if settings.environment == "production" else "/openapi.json",
)


class SecurityHeadersMiddleware:
    """SEC-005: baseline security headers on every response; API data is never cached.
    Plain ASGI (not BaseHTTPMiddleware) so responses are not re-wrapped or re-scheduled."""

    HEADERS = [(b"x-content-type-options", b"nosniff"),
               (b"strict-transport-security", b"max-age=63072000; includeSubDomains"),
               (b"x-frame-options", b"DENY")]

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        is_api = scope["path"].startswith("/api")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if not (is_api and k.lower() == b"cache-control")]
                present = {k.lower() for k, _ in headers}
                headers += [(k, v) for k, v in self.HEADERS if k not in present]
                if is_api:
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodySizeLimitMiddleware:
    """SEC-007: FastAPI reads and JSON-parses a request body BEFORE dependencies such as the auth check run, so without
    a cap an unauthenticated client could make the server buffer and parse arbitrarily large bodies (memory DoS on a
    512 MB instance). Reject anything over MAX_BODY_BYTES with 413 here, before the app sees it: first from the
    declared Content-Length, then by counting the bytes actually streamed (chunked uploads have no Content-Length)."""

    def __init__(self, app, max_bytes: int):
        self.app, self.max_bytes = app, max_bytes

    @staticmethod
    async def _reject(send, status: int, detail: str) -> None:
        body = ('{"detail":"%s"}' % detail).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                size = int(declared)
            except ValueError:
                return await self._reject(send, 400, "invalid content-length")
            if size > self.max_bytes:
                return await self._reject(send, 413, f"request body too large (max {self.max_bytes} bytes)")
        chunks, total = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_bytes:
                return await self._reject(send, 413, f"request body too large (max {self.max_bytes} bytes)")
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


# Innermost first: the size check runs inside the security-header and CORS layers, so a 413 still carries them.
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["content-type", "x-operator-key", "authorization"],
)
app.include_router(router)
app.include_router(fixora_router)
