"""Per-minute metric roll-ups (FIXORA phase 8).

Raw samples are deleted after SAMPLE_RETENTION_MINUTES (120). Before that, every completed minute of a service's
samples is summarised into one `metric_rollups` row (min/avg/max/p95 per metric), kept for 7 days. Minutes without
samples get no row: gaps stay gaps.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.anomaly.detector import METRICS
from app.database import aware
from app.database.models import MetricRollup, MetricSample
from app.incidents.service import now
from app.predict.stats import percentile

ROLLUP_KEEP = timedelta(days=7)


def floor_minute(dt: datetime) -> datetime:
    return dt.replace(second=0, microsecond=0)


def summarise(rows: list[dict]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for m in (*METRICS, "uptime_s"):  # uptime lets trend analysis see restarts (it goes down)
        vals = [float(d[m]) for d in rows if isinstance(d.get(m), (int, float))]
        if vals:
            out[m] = {"min": min(vals), "avg": round(sum(vals) / len(vals), 4), "max": max(vals),
                      "p95": percentile(vals, 95)}
    return out


def roll_up(db: Session, at: datetime | None = None) -> int:
    """Summarise every completed minute not rolled up yet. Idempotent; returns the number of rows written."""
    t = at or now()
    end = floor_minute(t)  # only completed minutes
    written = 0
    for svc in db.scalars(select(MetricSample.service).distinct()).all():
        last = db.scalar(select(func.max(MetricRollup.minute)).where(MetricRollup.service == svc))
        q = select(MetricSample.ts, MetricSample.data).where(MetricSample.service == svc, MetricSample.ts < end)
        if last is not None:
            q = q.where(MetricSample.ts >= aware(last) + timedelta(minutes=1))
        groups: dict[datetime, list[dict]] = defaultdict(list)
        for ts, data in db.execute(q.order_by(MetricSample.ts)).all():
            groups[floor_minute(aware(ts))].append(data)
        for minute, rows in sorted(groups.items()):
            db.add(MetricRollup(service=svc, minute=minute, samples=len(rows), data=summarise(rows)))
            written += 1
    db.execute(delete(MetricRollup).where(MetricRollup.minute < t - ROLLUP_KEEP))
    return written
