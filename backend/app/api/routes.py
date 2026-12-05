"""REST API. Public GETs are read-only (the audit log needs the operator key); every state change needs the operator
key or the agent token.
Full reference: docs/API.md (and live OpenAPI docs at /docs)."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.investigator import ai_status, start_investigation
from app.ai.schema import EXECUTABLE_ACTIONS
from app.anomaly.detector import detector
from app.api.deps import limit_verify, require_agent, require_operator
from app.config import settings
from app.database import get_db, unit_of_work
from app.database.models import AuditLog, Incident, MetricSample, RecoveryOperation, TimelineEvent
from app.incidents.service import (
    ACTIVE_STATUSES,
    TERMINAL_STATUSES,
    get_thresholds,
    iso,
    now,
    serialize_event,
    serialize_incident,
    serialize_operation,
    set_thresholds,
    timeline,
)
from app.monitoring.ingest import ingest
from app.monitoring.store import BOOTED_AT, live
from app.recovery import service as recovery
from app.schemas import (
    ApproveRequest,
    InjectFailureRequest,
    JobResult,
    RecoverRequest,
    RejectRequest,
    TelemetryPush,
    ThresholdUpdate,
)

VERSION = "1.0.0"
router = APIRouter()
STALE_AFTER_S = 15


# ================================================================ helpers
def _target_status(sample: dict | None, th: dict) -> tuple[str, str]:
    if not sample:
        return "unknown", "no telemetry received yet"
    age = time.time() - sample["ts"]
    if age > STALE_AFTER_S:
        return "unknown", f"no telemetry for {age:.0f}s (agent offline?)"
    if sample.get("health") == "down":
        return "down", "; ".join(sample.get("health_detail") or ["health check failing"])
    breaches = detector.breaches(sample, th)
    if sample.get("health") == "degraded":
        return "degraded", "; ".join(sample.get("health_detail") or ["degraded"])
    if breaches:
        return "warning", "; ".join(b.message for b in breaches)
    return "healthy", "all checks passing"


def _availability(service: str) -> float | None:
    samples = live.recent_samples(service, 600)
    if not samples:
        return None
    return round(sum(1 for s in samples if s.get("health") != "down") / len(samples), 4)


def _public_sample(sample: dict | None) -> dict | None:
    if not sample:
        return None
    out = {k: v for k, v in sample.items() if k != "ts"}
    out["collected_at"] = iso(now() - timedelta(seconds=time.time() - sample["ts"]))
    out["age_s"] = round(time.time() - sample["ts"], 1)
    return out


# ================================================================ health / status
@router.get("/health", tags=["status"])
def health(db: Session = Depends(get_db)):
    """Liveness/readiness of the control plane (used by Render's health check)."""
    db.execute(select(1))
    return {"status": "ok", "service": "sentinel-control-plane", "version": VERSION,
            "environment": settings.environment, "uptime_s": round(time.time() - BOOTED_AT, 1),
            "agent_online": live.agent.online, "time": iso(now())}


@router.get("/api/status", tags=["status"])
def status():
    a = live.agent
    return {
        "backend": {"version": VERSION, "environment": settings.environment,
                    "uptime_s": round(time.time() - BOOTED_AT, 1), "database": settings.database_url.split(":")[0]},
        "ai": {"provider": "Google Gemini", "model": settings.gemini_model, "models": settings.gemini_models,
               "configured": bool(settings.gemini_api_key), **ai_status,
               "last_ok_at": iso(now() - timedelta(seconds=time.time() - ai_status["last_ok_at"])) if ai_status["last_ok_at"] else None,
               "fallback": "deterministic rule engine"},
        "agent": {"online": a.online, "agent_id": a.agent_id, "executor": a.executor,
                  "prometheus": a.prometheus_status,
                  "last_seen_s": round(time.time() - a.last_seen, 1) if a.last_seen else None},
        "security": {"operator_auth_configured": bool(settings.operator_api_key),
                     "agent_auth_configured": bool(settings.agent_token)},
    }


# ================================================================ metrics / services
@router.get("/api/metrics", tags=["monitoring"])
def metrics(db: Session = Depends(get_db)):
    th = get_thresholds(db)
    target = live.latest.get(settings.demo_service)
    t_status, t_reason = _target_status(target, th)
    active = db.scalars(select(Incident).where(Incident.status.in_(ACTIVE_STATUSES))).all()
    counts = dict(db.execute(select(Incident.status, func.count()).group_by(Incident.status)).all())
    durations = [d for (d,) in db.execute(select(Incident.recovery_duration_s).where(
        Incident.status == "recovered", Incident.recovery_duration_s.is_not(None))).all()]
    if any(i.severity == "critical" for i in active):
        overall = ("critical", f"{len(active)} active incident(s), at least one critical")
    elif active:
        overall = ("degraded", f"{len(active)} active incident(s)")
    elif t_status in ("warning", "degraded", "down"):
        overall = ("warning", t_reason)
    elif t_status == "unknown":
        overall = ("unknown", t_reason)
    else:
        overall = ("healthy", "all monitored services healthy, no active incidents")
    return {
        "generated_at": iso(now()),
        "overall": {"status": overall[0], "reason": overall[1]},
        "target": {"service": settings.demo_service, "status": t_status, "reason": t_reason,
                   "availability_10m": _availability(settings.demo_service), "sample": _public_sample(target)},
        "control_plane": _public_sample(live.latest.get("sentinel-control-plane")),
        "agent": {"online": live.agent.online, "executor": live.agent.executor,
                  "prometheus": live.agent.prometheus_status},
        "thresholds": th,
        "incidents": {
            "active": len(active),
            "recovered": counts.get("recovered", 0),
            "auto_resolved": counts.get("auto_resolved", 0),
            "total": sum(counts.values()),
            "mttr_avg_s": round(sum(durations) / len(durations), 1) if durations else None,
        },
    }


@router.get("/api/metrics/history", tags=["monitoring"])
def metrics_history(service: str = Query(default=None), minutes: int = Query(default=10, ge=1, le=120),
                    since: datetime | None = Query(default=None, description="only points newer than this ISO time"),
                    db: Session = Depends(get_db)):
    service = service or settings.demo_service
    start = now() - timedelta(minutes=minutes)
    q = select(MetricSample).where(MetricSample.service == service, MetricSample.ts >= start)
    if since is not None:
        # Incremental polling (API-001): the client already has everything up to `since`.
        since = since.astimezone(timezone.utc) if since.tzinfo else since.replace(tzinfo=timezone.utc)
        q = q.where(MetricSample.ts > since)
    rows = db.scalars(q.order_by(MetricSample.ts)).all()
    step = 1 if since is not None else max(1, len(rows) // 300)
    keys = ("cpu_percent", "memory_percent", "memory_mb", "latency_p50_ms", "latency_p95_ms", "error_rate",
            "request_rate", "health")
    return {"service": service, "points": [
        {"ts": iso(r.ts), **{k: r.data.get(k) for k in keys}} for r in rows[::step]
    ]}


@router.get("/api/services", tags=["monitoring"])
def services(db: Session = Depends(get_db)):
    th = get_thresholds(db)
    a = live.agent
    target = live.latest.get(settings.demo_service)
    t_status, t_reason = _target_status(target, th)
    cp = live.latest.get("sentinel-control-plane") or {}

    def row(name, kind, status, detail, sample=None, last=None, **extra):
        sample = sample or {}
        return {"name": name, "kind": kind, "status": status, "detail": detail,
                "cpu_percent": sample.get("cpu_percent"), "memory_mb": sample.get("memory_mb"),
                "memory_percent": sample.get("memory_percent"), "latency_p95_ms": sample.get("latency_p95_ms"),
                "error_rate": sample.get("error_rate"), "uptime_s": sample.get("uptime_s"),
                "last_check": last, **extra}

    prom = {"up": ("healthy", "scraping targets"), "down": ("down", "Prometheus unreachable from agent"),
            "not_configured": ("inactive", "not running (agent uses direct probes)")}.get(
        a.prometheus_status, ("unknown", a.prometheus_status))
    agent_last = iso(now() - timedelta(seconds=time.time() - a.last_seen)) if a.last_seen else None
    return {"services": [
        row(settings.demo_service, "monitored application", t_status, t_reason, target,
            iso(now() - timedelta(seconds=time.time() - target["ts"])) if target else None,
            availability=_availability(settings.demo_service),
            container=settings.demo_container, executor=a.executor,
            container_status=(target or {}).get("container_status"),
            sources=(target or {}).get("sources", {})),
        row("sentinel-control-plane", "FastAPI backend", "healthy", "serving API, anomaly engine, AI investigator",
            cp, iso(now()), availability=1.0),
        row("sentinel-recovery-agent", "local recovery agent",
            "healthy" if a.online else ("down" if a.last_seen else "inactive"),
            f"executor={a.executor}" if a.online else ("not reporting" if a.last_seen else "never connected"),
            None, agent_last),
        row("prometheus", "metrics database", prom[0] if a.online else "unknown", prom[1], None, agent_last),
    ]}


@router.get("/api/logs", tags=["monitoring"])
def logs(service: str = Query(default=None), limit: int = Query(default=100, ge=1, le=500)):
    lines = live.recent_logs(service or settings.demo_service, limit)
    return {"service": service or settings.demo_service,
            "lines": [{"ts": l["ts"], "line": l["line"]} for l in lines]}


# ================================================================ incidents
@router.get("/api/incidents", tags=["incidents"])
def list_incidents(status: str = Query(default="all", pattern="^(all|active|resolved)$"),
                   limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)):
    q = select(Incident).order_by(Incident.id.desc()).limit(limit)
    if status == "active":
        q = q.where(Incident.status.in_(ACTIVE_STATUSES))
    elif status == "resolved":
        q = q.where(Incident.status.not_in(ACTIVE_STATUSES))
    return {"incidents": [serialize_incident(db, i) for i in db.scalars(q).all()]}


@router.get("/api/incidents/{incident_id}", tags=["incidents"])
def get_incident(incident_id: int, db: Session = Depends(get_db)):
    inc = db.get(Incident, incident_id)
    if not inc:
        raise HTTPException(404, "incident not found")
    return serialize_incident(db, inc, full=True)


@router.get("/api/incidents/{incident_id}/timeline", tags=["incidents"])
def incident_timeline(incident_id: int, db: Session = Depends(get_db)):
    if not db.get(Incident, incident_id):
        raise HTTPException(404, "incident not found")
    rows = db.scalars(select(TimelineEvent).where(TimelineEvent.incident_id == incident_id)
                      .order_by(TimelineEvent.id)).all()
    return {"incident_id": incident_id, "events": [serialize_event(e) for e in rows]}


@router.get("/api/events", tags=["incidents"])
def events(limit: int = Query(default=30, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.scalars(select(TimelineEvent).order_by(TimelineEvent.id.desc()).limit(limit)).all()
    return {"events": [serialize_event(e) for e in rows]}


@router.post("/api/incidents/{incident_id}/investigate", tags=["incidents"], status_code=202)
def investigate(incident_id: int, actor: str = Depends(require_operator), db: Session = Depends(get_db)):
    inc = db.get(Incident, incident_id)
    if not inc:
        raise HTTPException(404, "incident not found")
    if inc.status in ("recovering", "verifying"):
        raise HTTPException(409, f"cannot re-investigate while '{inc.status}'")
    if inc.status in TERMINAL_STATUSES:
        raise HTTPException(409, f"incident is already '{inc.status}'; a new anomaly opens a new incident")
    if not start_investigation(incident_id, "requested by operator"):
        raise HTTPException(409, "an investigation is already running for this incident")
    return {"incident_id": incident_id, "status": "investigation_started"}


def _keep_denials(db: Session, fn):
    """Run a recovery-service call; on a 4xx denial, commit the audit rows it wrote before re-raising."""
    try:
        return fn()
    except HTTPException as exc:
        if exc.status_code in (400, 403, 409):
            db.commit()
        raise


@router.post("/api/incidents/{incident_id}/approve", tags=["recovery"])
def approve(incident_id: int, body: ApproveRequest, actor: str = Depends(require_operator)):
    with unit_of_work() as db:
        appr = _keep_denials(db, lambda: recovery.approve(db, incident_id, body.action, body.operator, body.comment))
        return {"approval_id": appr.id, "action": appr.action, "expires_at": iso(appr.expires_at)}


@router.post("/api/incidents/{incident_id}/reject", tags=["recovery"])
def reject(incident_id: int, body: RejectRequest, actor: str = Depends(require_operator)):
    with unit_of_work() as db:
        appr = _keep_denials(db, lambda: recovery.reject(db, incident_id, body.operator, body.reason))
        return {"approval_id": appr.id, "decision": "rejected"}


@router.post("/api/incidents/{incident_id}/recover", tags=["recovery"], status_code=202)
def recover(incident_id: int, body: RecoverRequest | None = None, actor: str = Depends(require_operator)):
    with unit_of_work() as db:
        op = _keep_denials(db, lambda: recovery.request_recovery(
            db, incident_id, body.approval_id if body else None, "operator"))
        return {"operation": serialize_operation(op), "agent_online": live.agent.online}


@router.get("/api/recovery/operations", tags=["recovery"])
def operations(limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)):
    rows = db.scalars(select(RecoveryOperation).order_by(RecoveryOperation.id.desc()).limit(limit)).all()
    return {"operations": [serialize_operation(o) for o in rows]}


@router.get("/api/audit", tags=["recovery"])
def audit_log(limit: int = Query(default=50, ge=1, le=500), actor: str = Depends(require_operator),
              db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return {"entries": [{"id": r.id, "ts": iso(r.ts), "actor": _mask_ip(r.actor), "action": r.action, "target": r.target,
                         "outcome": r.outcome, "detail": r.detail} for r in rows]}


def _mask_ip(actor: str) -> str:
    """Defence in depth (the audit API needs the operator key since SEC-002): show the network, not the full address of whoever failed to authenticate."""
    if not actor.startswith("ip:"):
        return actor
    ip = actor[3:]
    if "." in ip:
        return "ip:" + ".".join(ip.split(".")[:3] + ["x"])
    if ":" in ip:
        return "ip:" + ":".join(ip.split(":")[:3]) + ":…"
    return "ip:masked"


# ================================================================ demo controls / settings
@router.post("/api/demo/inject-failure", tags=["demo"], status_code=202)
def inject_failure(body: InjectFailureRequest, actor: str = Depends(require_operator)):
    with unit_of_work() as db:
        op = recovery.queue_failure_injection(db, body.scenario, "operator")
        return {"operation_id": op.id, "scenario": body.scenario, "agent_online": live.agent.online,
                "note": "Controlled demo failure — executed by the local agent on the demo application only"}


@router.post("/api/auth/verify", tags=["status"], dependencies=[Depends(limit_verify)])
def verify_operator(actor: str = Depends(require_operator)):
    return {"ok": True}


@router.get("/api/settings", tags=["settings"])
def get_settings(db: Session = Depends(get_db)):
    return {
        "thresholds": get_thresholds(db),
        "monitoring": {"agent_push_interval_s": 2, "stale_after_s": STALE_AFTER_S,
                       "agent_offline_after_s": settings.agent_offline_after_s,
                       "sample_retention_minutes": settings.sample_retention_minutes,
                       "monitored_service": settings.demo_service},
        "recovery": {"allowlist": EXECUTABLE_ACTIONS, "target_container": settings.demo_container,
                     "approval_ttl_s": settings.approval_ttl_s,
                     "job_dispatch_timeout_s": settings.job_dispatch_timeout_s,
                     "job_execution_timeout_s": settings.job_execution_timeout_s},
        "ai": {"provider": "Google Gemini", "model": settings.gemini_model, "models": settings.gemini_models,
               "configured": bool(settings.gemini_api_key)},
        "cors_origins": settings.cors_origins,
    }


@router.put("/api/settings/thresholds", tags=["settings"])
def update_thresholds(body: ThresholdUpdate, actor: str = Depends(require_operator)):
    with unit_of_work() as db:
        th = set_thresholds(db, body.model_dump(exclude_none=True))
        timeline(db, None, "settings_changed", "operator", "Anomaly thresholds updated",
                 **body.model_dump(exclude_none=True))
        return {"thresholds": th}


# ================================================================ agent channel
@router.post("/api/agent/telemetry", tags=["agent"])
def agent_telemetry(push: TelemetryPush, actor: str = Depends(require_agent)):
    return ingest(push)


@router.post("/api/agent/jobs/claim", tags=["agent"])
def agent_claim(agent_id: str = Query(max_length=80), actor: str = Depends(require_agent)):
    with unit_of_work() as db:
        return {"jobs": recovery.claim_jobs(db, agent_id)}


@router.post("/api/agent/jobs/{op_id}/result", tags=["agent"])
def agent_result(op_id: int, body: JobResult, agent_id: str = Query(max_length=80),
                 actor: str = Depends(require_agent)):
    with unit_of_work() as db:
        op, again = recovery.apply_result(db, op_id, body.status, body.output, body.error, agent_id)
        incident_id = op.incident_id
        result = serialize_operation(op)
    if again and incident_id:
        start_investigation(incident_id, "re-investigation after failed recovery")
    return result
