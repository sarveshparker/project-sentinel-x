"""Telemetry ingest: the hot path that turns raw samples into incidents.

agent push → persist sample → anomaly detection → open/correlate incident → AI investigation
                                              ↘ recovery verification / auto-resolution
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import delete, select

from app.ai.investigator import start_investigation
from app.anomaly.detector import detector
from app.config import settings
from app.database import unit_of_work
from app.database.models import AuditLog, MetricSample
from app.incidents.service import active_incident, audit, get_thresholds, now, open_or_correlate, timeline
from app.monitoring.store import live, self_metrics
from app.recovery.service import verification_step
from app.schemas import TelemetryPush

log = logging.getLogger("sentinel.monitoring")
_clean_streak: dict[str, int] = defaultdict(int)
_last_prune = 0.0


def ingest(push: TelemetryPush) -> dict:
    a = live.agent
    if not a.online:
        a.connected_since = time.time()
        with unit_of_work() as db:
            timeline(db, None, "agent_connected", "agent",
                     f"Recovery agent '{push.agent_id}' connected (executor: {push.executor})")
    a.agent_id, a.executor, a.prometheus_status, a.last_seen = push.agent_id, push.executor, push.prometheus_status, time.time()

    to_investigate: list[tuple[int, str]] = []
    opened: list[str] = []
    for svc in push.services:
        sample = svc.model_dump(exclude={"logs"})
        live.record(svc.service, sample, [l.model_dump() for l in svc.logs])
        with unit_of_work() as db:
            th = get_thresholds(db)
            # Component health is live-only (impact graph); keep the stored history row small.
            db.add(MetricSample(service=svc.service, data={k: v for k, v in sample.items() if k != "components"}))
            verification_step(db, svc.service, {**sample, "ts": time.time()})

            signals = [s.as_dict() for s in detector.evaluate(svc.service, sample, th)]
            inc = active_incident(db, svc.service)
            if signals:
                _clean_streak[svc.service] = 0
                known = len(inc.signals) if inc else 0
                waiting = inc is not None and inc.status == "awaiting_approval"
                inc, created = open_or_correlate(db, svc.service, signals)
                if created:
                    db.flush()
                    to_investigate.append((inc.id, "automatic, on detection"))
                    opened.append(inc.code)
                elif waiting and len(inc.signals) > known:
                    # The evidence changed under a diagnosis nobody has acted on yet: diagnose again.
                    to_investigate.append((inc.id, "new correlated signal"))
            elif detector.breaches(sample, th) or sample.get("health") != "healthy":
                _clean_streak[svc.service] = 0
            else:
                _clean_streak[svc.service] += 1
                # Metrics went back to normal on their own while nobody acted → auto-resolve.
                if inc and inc.status in ("open", "awaiting_approval", "rejected") \
                        and _clean_streak[svc.service] >= int(th["verify_samples"]) * 3:
                    inc.status = "auto_resolved"
                    inc.recovery_status = "not_required"
                    inc.resolved_at = now()
                    timeline(db, inc.id, "auto_resolved", "system",
                             f"Metrics returned to normal for {_clean_streak[svc.service]} consecutive samples "
                             "without intervention; incident auto-resolved")
    for iid, trigger in to_investigate:
        start_investigation(iid, trigger)
    return {"accepted": len(push.services), "incidents_opened": opened}


# SEC-008: failed-credential rows come from unauthenticated clients, so their volume is not under our control.
# Keep them for a day and never more than the newest AUTH_DENIAL_CAP; every other audit row is kept.
AUTH_DENIAL_ACTIONS = ("operator_auth", "agent_auth")
AUTH_DENIAL_RETENTION = timedelta(hours=24)
AUTH_DENIAL_CAP = 2000


def prune_auth_denials(db) -> None:
    is_denial = AuditLog.action.in_(AUTH_DENIAL_ACTIONS)
    db.execute(delete(AuditLog).where(is_denial, AuditLog.ts < now() - AUTH_DENIAL_RETENTION))
    cutoff = db.scalar(select(AuditLog.id).where(is_denial).order_by(AuditLog.id.desc())
                       .offset(AUTH_DENIAL_CAP).limit(1))
    if cutoff is not None:
        db.execute(delete(AuditLog).where(is_denial, AuditLog.id <= cutoff))


def supervisor_tick() -> list[int]:
    """Periodic housekeeping (every 2 s): self-metrics, agent liveness, timeouts, retention."""
    global _last_prune
    pruned = False
    from app.recovery.service import supervise

    from app.deployments.service import check_regressions

    sm = self_metrics()
    live.record(sm["service"], sm, [])
    with unit_of_work() as db:
        db.add(MetricSample(service=sm["service"], data=sm))
        a = live.agent
        if a.last_seen and not a.online and a.connected_since:
            a.connected_since = 0.0
            timeline(db, None, "agent_offline", "system",
                     f"Recovery agent '{a.agent_id}' stopped reporting (> {settings.agent_offline_after_s:.0f}s)")
            audit(db, "system", "agent_offline", a.agent_id or "agent", "failed")
        reinvestigate = supervise(db)
        regressions = check_regressions(db)
        if time.time() - _last_prune > 60:
            _last_prune = time.time()
            pruned = True
            from app.predict.rollups import roll_up
            from app.replay.service import archive_due
            archive_due(db)  # copy incident metric windows before retention deletes them (phase 7 replay)
            roll_up(db)  # per-minute summaries kept 7 days (phase 8 predict); same transaction as the delete below
            db.execute(delete(MetricSample).where(
                MetricSample.ts < now() - timedelta(minutes=settings.sample_retention_minutes)))
            prune_auth_denials(db)
    if pruned:
        # Early-warning alerts get their own transaction, so a failure here can never undo the housekeeping above.
        try:
            from app.predict.service import warn_due
            with unit_of_work() as db:
                warn_due(db)
        except Exception:
            log.exception("early-warning check failed")
    for iid, trigger in regressions:  # bad deploy detected: diagnose now (as on detection), not as a re-investigation
        start_investigation(iid, trigger)
    return reinvestigate
