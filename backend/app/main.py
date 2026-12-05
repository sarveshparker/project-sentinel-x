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
        timeline(db, None, "control_plane_started", "system", f"Sentinel control plane v{VERSION} started")
    missing = [n for n, v in (("OPERATOR_API_KEY", settings.operator_api_key), ("AGENT_TOKEN", settings.agent_token),
                              ("GEMINI_API_KEY", settings.gemini_api_key)) if not v]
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


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["content-type", "x-operator-key", "authorization"],
)
app.include_router(router)
