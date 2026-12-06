"""Advanced intelligence API (the FIXORA upgrade). Read-only GETs are public like the rest of the dashboard;
anything that changes state requires the operator key and goes through the existing approval workflow.
Reference: docs/API.md, section "Advanced intelligence"."""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import RateLimiter, _client, require_operator
from app.api.routes import STALE_AFTER_S, _keep_denials, _target_status
from app.config import settings
from app.copilot import service as copilot
from app.database import get_db, unit_of_work
from app.deployments import service as deployments
from app.impact.analysis import analyse, blast_radius, downstream, impact_score, upstream
from app.impact.topology import CRITICALITY_WEIGHT, EDGES, NODE_BY_ID, NODES
from app.incidents.service import get_thresholds, iso, now
from app.monitoring.store import live
from app.schemas import CopilotAsk, DeployRequest

router = APIRouter(prefix="/api", tags=["advanced intelligence"])


# ================================================================ impact
def observe_health(db: Session) -> tuple[dict[str, str], dict[str, str], dict[str, dict]]:
    """Current state of every node from real signals only. Returns (status, detail, metrics) keyed by node id."""
    status: dict[str, str] = {}
    detail: dict[str, str] = {}
    metrics: dict[str, dict] = {}

    target = live.latest.get(settings.demo_service)
    st, why = _target_status(target, get_thresholds(db))
    status[settings.demo_service] = "degraded" if st == "warning" else st
    detail[settings.demo_service] = why

    fresh = bool(target) and time.time() - target["ts"] <= STALE_AFTER_S
    reported = {c["name"]: c for c in (target or {}).get("components", [])} if fresh else {}
    for n in NODES:
        if n.parent and n.id != settings.demo_service:
            c = reported.get(n.id)
            status[n.id] = c["status"] if c else "unknown"
            detail[n.id] = c["detail"] if c else (
                "no telemetry (agent offline)" if not fresh else "not reported by the service (older demo app or agent)")
            if c and c.get("metrics"):
                metrics[n.id] = c["metrics"]

    status["sentinel-control-plane"], detail["sentinel-control-plane"] = "healthy", "serving this request"
    t0 = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        ms = (time.perf_counter() - t0) * 1000
        status["sentinel-database"] = "healthy" if ms < 500 else "degraded"
        detail["sentinel-database"] = f"{db.get_bind().dialect.name}: SELECT 1 answered in {ms:.1f} ms"
        metrics["sentinel-database"] = {"query_ms": round(ms, 1)}
    except Exception as exc:  # pragma: no cover - only when the DB is really down
        status["sentinel-database"], detail["sentinel-database"] = "down", f"query failed ({type(exc).__name__})"

    a = live.agent
    if a.online:
        status["sentinel-recovery-agent"] = "healthy"
        detail["sentinel-recovery-agent"] = f"'{a.agent_id}' reporting (executor: {a.executor})"
    elif a.last_seen:
        status["sentinel-recovery-agent"] = "down"
        detail["sentinel-recovery-agent"] = f"no telemetry for {time.time() - a.last_seen:.0f} s"
    else:
        status["sentinel-recovery-agent"], detail["sentinel-recovery-agent"] = "unknown", "never connected"

    prom = {"up": ("healthy", "scraping targets"), "down": ("down", "unreachable from the agent"),
            "not_configured": ("unknown", "not running (the agent uses direct probes)")}
    status["prometheus"], detail["prometheus"] = prom.get(a.prometheus_status, ("unknown", a.prometheus_status)) \
        if a.online else ("unknown", "no agent connected")
    return status, detail, metrics


def _node_out(n, status, detail, metrics) -> dict[str, Any]:
    return {"id": n.id, "label": n.label, "kind": n.kind, "criticality": n.criticality,
            "customer_facing": n.customer_facing, "business": n.business, "parent": n.parent,
            "status": status.get(n.id, "unknown"), "detail": detail.get(n.id, ""), "metrics": metrics.get(n.id, {}),
            "impact_score": impact_score(n.id)}


@router.get("/impact")
def impact_graph(db: Session = Depends(get_db)):
    """The dependency graph with live health, plus origin/symptom analysis and recovery order."""
    status, detail, metrics = observe_health(db)
    return {
        "generated_at": iso(now()),
        "nodes": [_node_out(n, status, detail, metrics) for n in NODES],
        "edges": [{"source": e.source, "target": e.target, "kind": e.kind, "strength": e.strength,
                   "evidence": e.evidence} for e in EDGES],
        "analysis": analyse(status),
        "weights": CRITICALITY_WEIGHT,
    }


@router.get("/impact/{node_id}")
def impact_node(node_id: str, db: Session = Depends(get_db)):
    """Upstream and downstream of one component, and its blast radius if it failed (a what-if, even when healthy)."""
    n = NODE_BY_ID.get(node_id)
    if not n:
        raise HTTPException(404, "unknown component")
    status, detail, metrics = observe_health(db)

    def rows(items):
        return [{**r, "label": NODE_BY_ID[r["id"]].label, "status": status.get(r["id"], "unknown")} for r in items]

    br = blast_radius(node_id, status)
    br["affected"], br["at_risk"] = rows(br["affected"]), rows(br["at_risk"])
    return {"node": _node_out(n, status, detail, metrics), "upstream": rows(upstream(node_id)),
            "downstream": rows(downstream(node_id)), "blast_radius": br,
            "edges": [{"source": e.source, "target": e.target, "kind": e.kind, "strength": e.strength,
                       "evidence": e.evidence} for e in EDGES if node_id in (e.source, e.target)]}


# ================================================================ copilot
# Public and read-only like the rest of the dashboard's GETs, but it can cost money (Claude), so: 8 questions per
# minute per client IP, plus the daily budget in copilot.service. Over the limit → 429 with Retry-After.
copilot_limiter = RateLimiter(8)


@router.get("/copilot/status")
def copilot_status():
    """Whether Claude is configured (never the key), the model, today's AI budget use, and suggested questions."""
    return copilot.status()


@router.post("/copilot/ask")
def copilot_ask(body: CopilotAsk, request: Request, db: Session = Depends(get_db)):
    """Answer a question from read-only tools, with citations. Claude when configured, otherwise deterministic."""
    ip = _client(request)
    wait = copilot_limiter.retry_after(ip)
    if wait:
        raise HTTPException(429, "too many Copilot questions; try again shortly", headers={"Retry-After": str(wait)})
    copilot_limiter.hit(ip)
    return copilot.ask(db, body.question, body.conversation_id)


@router.get("/copilot/conversations/{conversation_id}")
def copilot_conversation(conversation_id: str = Path(pattern=r"^[0-9a-f]{32}$"), db: Session = Depends(get_db)):
    conv = copilot.conversation(db, conversation_id)
    if not conv:
        raise HTTPException(404, "conversation not found")
    return conv


# ================================================================ deployments and rollback (phase 5)
@router.get("/deployments")
def deployments_overview(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    """Running release (as reported by the app), last known good, rollback target, and deployment history with the
    before/after regression check."""
    return deployments.overview(db, limit)


@router.post("/deployments", status_code=202)
def deploy(body: DeployRequest, actor: str = Depends(require_operator)):
    """Demo control: deploy one of the demo app's built-in releases. Refused while another operation is in flight or
    an incident is active. Rolling back for an incident is not done here: it is the approved `rollback_deployment`."""
    with unit_of_work() as db:
        _op, dep = _keep_denials(db, lambda: deployments.queue_deploy(db, body.version, body.note, "operator"))
        return {"deployment": deployments.serialize(db, dep), "agent_online": live.agent.online,
                "note": "Demo control: the local agent deploys a release built into the demo application only"}


# ================================================================ priority (phase 6)
@router.get("/priority")
def priority_queue(scope: str = Query(default="active", pattern="^(active|all)$"),
                   limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    """Incidents ranked by a reproducible priority score (0-100), each with its factor breakdown, reasons, affected
    components, investigation order and recommended response. The weights are returned with the result."""
    from app.priority.scoring import queue
    return queue(db, scope, limit)


# ================================================================ predict (phase 8)
@router.get("/predictions")
def predicted_risks(window: int = Query(default=15), db: Session = Depends(get_db)):
    """Confirmed incidents, detected anomalies and predicted risks, kept apart. Trends come from least squares over
    recorded metrics; a time-to-threshold is only given when statistically defensible. Read-only."""
    from app.predict.service import WINDOWS, predictions
    if window not in WINDOWS:
        raise HTTPException(422, f"window must be one of {', '.join(str(w) for w in sorted(WINDOWS))} (minutes)")
    return predictions(db, window)


# ================================================================ replay (phase 7)
def _incident_or_404(db: Session, incident_id: int):
    from app.database.models import Incident
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(404, "incident not found")
    return inc


@router.get("/incidents/{incident_id}/replay")
def incident_replay(incident_id: int, db: Session = Depends(get_db)):
    """Everything recorded about one incident, in order: the 11 stages from normal state to final status (each with
    its real timestamp, or marked not reached / not applicable / unavailable), the metric window, durations,
    before/after metrics, related demo controls and deployments, and the merged event list."""
    from app.replay.service import build
    return build(db, _incident_or_404(db, incident_id))


@router.get("/incidents/{incident_id}/replay/audit")
def incident_replay_audit(incident_id: int, actor: str = Depends(require_operator), db: Session = Depends(get_db)):
    """Audit-log rows about this incident and its recovery operations. Operator only, like the full audit log."""
    from app.replay.service import audit_for
    return {"incident_id": incident_id, "entries": audit_for(db, _incident_or_404(db, incident_id))}


# ================================================================ knowledge (phase 9)
@router.get("/knowledge")
def knowledge_overview(db: Session = Depends(get_db)):
    """Failure patterns per category (counts, signals, verified and failed actions, recovery time), totals, the
    runbook list and the method. Computed from stored incidents; read-only."""
    from app.knowledge.service import overview
    return overview(db)


@router.get("/knowledge/search")
def knowledge_search(q: str = Query(min_length=1, max_length=200), limit: int = Query(default=20, ge=1, le=50),
                     db: Session = Depends(get_db)):
    """Keyword search over past incidents (titles, causes, diagnoses, signals, actions, verification results) and
    runbooks. Every hit lists the words it matched. Read-only."""
    from app.knowledge.service import search
    return search(db, q, limit)


@router.get("/knowledge/similar/{incident_id}")
def knowledge_similar(incident_id: int, limit: int = Query(default=5, ge=1, le=10), db: Session = Depends(get_db)):
    """The most similar other incidents (score 0-100 with its factors), what was verified for them, the runbook for
    this incident's category, and suggested actions, each re-checked against current conditions and recovery
    policy. Suggestions never start or approve anything."""
    from app.knowledge.service import similar_view
    return similar_view(db, _incident_or_404(db, incident_id), limit)


@router.get("/knowledge/runbooks")
def knowledge_runbooks():
    from app.knowledge.runbooks import RUNBOOK_VERSION, all_runbooks
    return {"version": RUNBOOK_VERSION, "runbooks": all_runbooks()}


@router.get("/knowledge/runbooks/{category}")
def knowledge_runbook(category: str = Path(max_length=40)):
    from app.knowledge.runbooks import runbook
    rb = runbook(category)
    if rb is None:
        raise HTTPException(404, "no runbook for that category")
    return rb


# ================================================================ optimize (phase 10)
@router.get("/optimize")
def optimization(window: int = Query(default=1440), db: Session = Depends(get_db)):
    """Resource findings (over-provisioned memory, excessive usage, repeated CPU spikes, memory released only by
    restarts, idle demo service) with evidence, recommendations, risks, ESTIMATED savings and, separately, VERIFIED
    savings. Read-only: CODE HIRA never changes an allocation."""
    from app.optimize.service import WINDOWS, optimize
    if window not in WINDOWS:
        raise HTTPException(422, f"window must be one of {', '.join(str(w) for w in sorted(WINDOWS))} (minutes)")
    return optimize(db, window)
