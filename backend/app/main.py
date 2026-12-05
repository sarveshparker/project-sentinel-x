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
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["content-type", "x-operator-key", "authorization"],
)
app.include_router(router)
