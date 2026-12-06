"""Predictive risk (FIXORA phase 8): trends in recorded metrics, never a promise that something will fail.

Three things are kept apart on purpose:
- confirmed incidents: rows in `incidents` that are still active;
- detected anomalies: recent samples that are over a threshold right now (the detector's own rule);
- predicted risks: a statistically significant trend that, if it continued, would reach a threshold.

Method (deterministic, documented in `METHOD`): ordinary least squares over bucket averages of the chosen window.
A time-to-threshold estimate is only given when the rise is significant (t ≥ 2), the line explains the data
(R² ≥ 0.6), there are at least 10 points, and the crossing falls within the time span actually observed. Its range
comes from the slope's ±2 standard errors. No accuracy figure is shown: it has not been measured.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.anomaly.detector import METRICS, detector, fmt
from app.database import aware
from app.database.models import Incident, MetricRollup, MetricSample, TimelineEvent
from app.incidents.service import ACTIVE_STATUSES, get_thresholds, iso, now, serialize_event, timeline
from app.predict.stats import Fit, linear_fit

MODEL = "trend-ols-v1"
# window (minutes) → (source, bucket size in minutes). The 15-minute view reads raw samples so a new trend shows up
# within a few minutes; longer views read the per-minute roll-ups.
WINDOWS: dict[int, tuple[str, float]] = {15: ("samples", 0.25), 60: ("rollups", 1), 360: ("rollups", 3),
                                         1440: ("rollups", 12)}
MIN_POINTS = 10
MIN_R2 = 0.6
T_SIG = 2.0  # |slope| ≥ 2 standard errors ≈ 95 % for independent errors (see METHOD caveat)
# A significant trend is ignored unless the fitted line moves at least this much across the window.
MIN_CHANGE = {"cpu_percent": 5.0, "memory_percent": 5.0, "latency_p95_ms": 50.0, "error_rate": 0.02}
ANOMALY_LOOKBACK = timedelta(minutes=5)
INSTABILITY_LOOKBACK = timedelta(minutes=15)
RECURRENCE_LOOKBACK = timedelta(days=7)
WARN_WITHIN_MIN = 60  # early-warning alert when a defensible crossing estimate is this close
WARN_REPEAT = timedelta(minutes=30)  # one alert per service and metric per 30 min

RISK_FACTORS = (
    ("trend", "Projected threshold crossing", 45,
     "45 if a significant trend would reach a threshold within 15 min, 30 within 60 min, 20 later (but within the "
     "observed span); 10 for a significant rise whose crossing cannot be estimated reliably."),
    ("proximity", "Distance to threshold", 20,
     "Latest value of the worst metric: 20 at 90 % or more of its threshold, 12 at 75 %, 6 at 60 %."),
    ("instability", "Recent threshold breaches", 15,
     "Samples over a threshold in the last 15 min: 5 for 1-4, 10 for 5-14, 15 for 15 or more."),
    ("recurrence", "Repeated incidents", 20, "5 per incident on this service in the last 7 days, up to 20."),
)
LEVELS = ((60, "high", "High"), (35, "elevated", "Elevated"), (15, "low", "Low"), (0, "minimal", "Minimal"))

METHOD = {
    "model": MODEL,
    "fit": "Ordinary least squares on bucket averages (value against time in minutes).",
    "significance": f"A trend counts as rising or falling only if |slope| ≥ {T_SIG:g} standard errors and the line "
                    "moves at least a minimum amount across the window (CPU/memory 5 points, p95 latency 50 ms, "
                    "error rate 2 points). A rise also has to continue in the most recent half of the window; "
                    "otherwise it is reported as a change of direction. After a restart (uptime went down) only "
                    "data since the restart is fitted.",
    "time_to_threshold": f"Only when the trend is rising and significant, R² ≥ {MIN_R2:g}, there are at least "
                         f"{MIN_POINTS} points and the crossing falls within the time span actually observed. The range "
                         "covers the slope ±2 standard errors and the estimate from the most recent half of the window.",
    "caveats": [
        "A straight-line trend assumes the recent pattern continues. Restarts, traffic changes and fixes break it.",
        "Neighbouring samples are correlated, so the significance test is optimistic; it is a filter, not a proof.",
        "No accuracy figure is shown because CODE HIRA has not measured how often these estimates come true.",
    ],
    "disclaimer": "Predicted risks are estimates from recorded trends. They do not mean a failure will happen.",
}


# ---------------------------------------------------------------- series
def _series(db: Session, service: str, window: int, at: datetime
            ) -> tuple[dict[str, list[dict]], str, int, datetime | None]:
    """Bucketed points per metric: {"ts", "avg", "max", "samples"}; also the data source, the raw count and the time of
    the latest restart in the window (uptime went down), if any."""
    source, size_min = WINDOWS[window]
    start = at - timedelta(minutes=window)
    size = timedelta(minutes=size_min)
    last_k = int(window / size_min) - 1
    buckets: dict[int, list[tuple[dict, int]]] = defaultdict(list)  # bucket → [(per-metric stats, weight)]
    count = 0
    restart: datetime | None = None
    prev_up: float | None = None
    if source == "samples":
        for ts, d in db.execute(select(MetricSample.ts, MetricSample.data).where(
                MetricSample.service == service, MetricSample.ts >= start, MetricSample.ts <= at)
                .order_by(MetricSample.ts)).all():
            up = d.get("uptime_s")
            if isinstance(up, (int, float)):
                if prev_up is not None and up < prev_up:
                    restart = aware(ts)
                prev_up = up
            k = min(last_k, int((aware(ts) - start) / size))
            buckets[k].append(({m: {"avg": d[m], "max": d[m]} for m in METRICS
                                if isinstance(d.get(m), (int, float))}, 1))
            count += 1
    else:
        for r in db.scalars(select(MetricRollup).where(MetricRollup.service == service, MetricRollup.minute >= start,
                                                       MetricRollup.minute <= at).order_by(MetricRollup.minute)).all():
            up = r.data.get("uptime_s")
            if up:
                if prev_up is not None and up["min"] < prev_up:
                    restart = aware(r.minute)
                prev_up = up["max"]
            k = min(last_k, int((aware(r.minute) - start) / size))
            buckets[k].append((r.data, r.samples))
            count += r.samples
    out: dict[str, list[dict]] = {m: [] for m in METRICS}
    for k in sorted(buckets):
        centre = start + size * k + size / 2
        for m in METRICS:
            parts = [(s[m], w) for s, w in buckets[k] if m in s]
            if not parts:
                continue
            weight = sum(w for _s, w in parts)
            out[m].append({"ts": iso(centre), "avg": round(sum(s["avg"] * w for s, w in parts) / weight, 4),
                           "max": max(s["max"] for s, _w in parts), "samples": weight})
    return out, source, count, restart


def _minutes(a: str, b: datetime) -> float:
    return (datetime.fromisoformat(a) - b).total_seconds() / 60


# ---------------------------------------------------------------- one metric
def analyse_metric(metric: str, points: list[dict], threshold: float, window_start: datetime,
                   restart: datetime | None = None, bucket_min: float = 0.25) -> dict[str, Any]:
    """`points` are all bucket averages (charted). After a restart only buckets that start after it are fitted: a
    straight line across a reset would describe neither side."""
    _key, unit, label = METRICS[metric]
    base = {"metric": metric, "label": label, "unit": unit, "threshold": threshold,
            "threshold_text": fmt(metric, threshold), "points": points, "fit": None, "eta": None, "line": [],
            "projection": [], "last": points[-1]["avg"] if points else None, "restart_at": iso(restart),
            "last_text": fmt(metric, points[-1]["avg"]) if points else "—"}
    half = timedelta(minutes=bucket_min / 2)
    fit_pts = [p for p in points if not restart or datetime.fromisoformat(p["ts"]) - half >= restart]
    since = "since the service restarted (uptime went down)" if restart else "in this window"
    if len(fit_pts) < MIN_POINTS:
        return {**base, "state": "insufficient_data",
                "summary": f"Only {len(fit_pts)} data points {since}; at least {MIN_POINTS} are needed for a trend.",
                "eta_note": "Not enough data."}
    points = fit_pts
    xs = [_minutes(p["ts"], window_start) for p in points]
    ys = [p["avg"] for p in points]
    f = linear_fit(xs, ys)
    if f is None:
        return {**base, "state": "insufficient_data", "summary": "The points do not span any time.", "eta_note": "Not enough data."}
    span = xs[-1] - xs[0]
    change = f.slope * span
    fit = {"n": f.n, "slope_per_min": round(f.slope, 5), "r2": round(f.r2, 3), "t": _num(f.t),
           "change": round(change, 4), "span_min": round(span, 1),
           "slope_text": f"{'+' if f.slope >= 0 else '−'}{fmt(metric, abs(f.slope))}/min"}
    line = [{"ts": points[0]["ts"], "value": round(f.at(xs[0]), 4)}, {"ts": points[-1]["ts"], "value": round(f.at(xs[-1]), 4)}]
    base = {**base, "fit": fit, "line": line}
    last = ys[-1]
    significant = abs(f.t) >= T_SIG and abs(change) >= MIN_CHANGE[metric]
    trend_words = (f"{fit['slope_text']} over the last {span:.0f} min (R² {f.r2:.2f}, {f.n} points"
                   + (", since the restart" if restart else "") + ")")

    if last > threshold:
        return {**base, "state": "above_threshold",
                "summary": f"Already over the threshold ({fmt(metric, last)} > {fmt(metric, threshold)}): this is a "
                           "detected anomaly, not a prediction.",
                "eta_note": "Already over the threshold."}
    if not significant:
        state = "stable"
        why = ("no statistically significant trend" if abs(f.t) < T_SIG
               else f"the change ({fmt(metric, abs(change))}) is below the {fmt(metric, MIN_CHANGE[metric])} minimum")
        return {**base, "state": state, "summary": f"Stable: {why} ({fit['slope_text']}, R² {f.r2:.2f}).",
                "eta_note": "No rising trend, so no time-to-threshold."}
    if f.slope < 0:
        return {**base, "state": "falling", "summary": f"Falling: {trend_words}.",
                "eta_note": "Falling, so no time-to-threshold."}
    # Consistency: the most recent half must also be rising, or the window holds a change of direction.
    h = len(xs) // 2
    recent = linear_fit(xs[h:], ys[h:]) if len(xs) - h >= 5 else None
    if recent is None or recent.slope <= 0:
        r_text = (f"{'+' if recent.slope >= 0 else '−'}{fmt(metric, abs(recent.slope))}/min" if recent else "unknown")
        return {**base, "state": "mixed",
                "summary": f"Changed direction: {trend_words} overall, but the most recent half is not rising "
                           f"({r_text}). No prediction.",
                "eta_note": "The trend changed direction within the window, so no time-to-threshold."}

    eta, note = _eta(f, xs[-1], threshold, span, metric, recent)
    proj = []
    if eta:
        last_ts = datetime.fromisoformat(points[-1]["ts"])
        eta["at"] = iso(last_ts + timedelta(minutes=eta["minutes"]))
        proj = [{"ts": points[-1]["ts"], "value": round(f.at(xs[-1]), 4)}, {"ts": eta["at"], "value": threshold}]
    summary = f"Rising: {trend_words}. " + (
        f"If it continued at this rate it would reach {fmt(metric, threshold)} in about {mins(eta['minutes'])} "
        f"({_range_text(eta)}). An estimate, not a certainty." if eta else note)
    return {**base, "state": "rising", "eta": eta, "eta_note": note, "projection": proj, "summary": summary}


def _eta(f: Fit, x_last: float, threshold: float, span: float, metric: str,
         recent: Fit | None = None) -> tuple[dict | None, str]:
    """Central estimate from the whole-window fit. The range spans the slope ±2 standard errors AND the estimate from
    the most recent half: neighbouring samples are correlated, so standard errors alone understate the uncertainty,
    and an accelerating trend makes the whole-window slope too low."""
    if f.r2 < MIN_R2:
        return None, (f"No time-to-threshold: the straight line explains too little of the data "
                      f"(R² {f.r2:.2f} < {MIN_R2:g}).")
    remaining = threshold - f.at(x_last)
    if remaining <= 0:
        return None, "The fitted line is already at the threshold; watch for a detected anomaly."
    minutes = remaining / f.slope
    if minutes > span:
        return None, (f"No time-to-threshold: at this rate the crossing would be further away than the {span:.0f} min "
                      "observed, and CODE HIRA does not extrapolate beyond what it has seen.")
    hi, lo = f.slope + T_SIG * f.se_slope, f.slope - T_SIG * f.se_slope
    low = remaining / hi
    high = remaining / lo if lo > 0 else None
    if recent and recent.slope > 0 and threshold - recent.at(x_last) > 0:
        alt = (threshold - recent.at(x_last)) / recent.slope
        low = min(low, alt)
        high = max(high, alt) if high is not None else None
    return {"minutes": round(minutes, 1), "low_minutes": round(low, 1),
            "high_minutes": round(high, 1) if high is not None and high <= span else None,
            "threshold_text": fmt(metric, threshold)}, "Estimated from the fitted trend."


def mins(m: float) -> str:
    """Minutes as people say them: one decimal under 10, whole minutes under 90, then hours."""
    return f"{m:.1f} min" if m < 10 else f"{m:.0f} min" if m < 90 else f"{m / 60:.1f} h"


def _range_text(eta: dict) -> str:
    hi = mins(eta["high_minutes"]) if eta["high_minutes"] is not None else "longer than the observed span"
    return f"range {mins(eta['low_minutes'])} to {hi}"


def _num(x: float) -> float | None:
    return round(x, 2) if math.isfinite(x) else None


# ---------------------------------------------------------------- service-level context
def _breaches(db: Session, service: str, th: dict, since: datetime) -> list[tuple[datetime, Any]]:
    rows = db.execute(select(MetricSample.ts, MetricSample.data).where(
        MetricSample.service == service, MetricSample.ts >= since).order_by(MetricSample.ts)).all()
    out = []
    for ts, d in rows:
        b = detector.breaches(d, th)  # metric thresholds and failing health checks
        if b:
            out.append((aware(ts), b))
    return out


def recurrence(db: Session, service: str, at: datetime) -> dict[str, Any]:
    incs = db.scalars(select(Incident).where(Incident.service == service,
                                             Incident.detected_at >= at - RECURRENCE_LOOKBACK)
                      .order_by(Incident.detected_at)).all()
    cats = Counter(i.root_cause_category or "undiagnosed" for i in incs)
    gaps = [(aware(b.detected_at) - aware(a.detected_at)).total_seconds() / 3600 for a, b in zip(incs, incs[1:])]
    return {"days": 7, "count": len(incs), "categories": dict(cats.most_common()),
            "repeated": [{"category": c, "count": n} for c, n in cats.most_common() if n >= 2],
            "median_gap_hours": round(median(gaps), 2) if gaps else None,
            "incidents": [{"id": i.id, "code": i.code, "title": i.title, "status": i.status,
                           "category": i.root_cause_category, "detected_at": iso(i.detected_at)} for i in incs[-8:]]}


def risk(metrics: list[dict], breach_count: int, rec: dict) -> dict[str, Any]:
    pts: dict[str, tuple[int, str]] = {}
    etas = [m["eta"]["minutes"] for m in metrics if m.get("eta")]
    rising = [m for m in metrics if m["state"] == "rising"]
    if etas:
        e = min(etas)
        pts["trend"] = (45 if e <= 15 else 30 if e <= 60 else 20,
                        f"a rising trend would reach a threshold in about {mins(e)}")
    elif rising:
        pts["trend"] = (10, f"{', '.join(m['label'] for m in rising)} rising, crossing not reliably estimable")
    else:
        pts["trend"] = (0, "no significant rising trend")
    ratios = [(m["last"] / m["threshold"], m) for m in metrics if m["last"] is not None and m["threshold"]]
    if ratios:
        r, m = max(ratios, key=lambda x: x[0])
        p = 20 if r >= 0.9 else 12 if r >= 0.75 else 6 if r >= 0.6 else 0
        pts["proximity"] = (p, f"{m['label']} at {r:.0%} of its threshold ({m['last_text']} of {m['threshold_text']})")
    else:
        pts["proximity"] = (0, "no recent values")
    b = breach_count
    pts["instability"] = (15 if b >= 15 else 10 if b >= 5 else 5 if b >= 1 else 0,
                          f"{b} sample(s) over a threshold in the last 15 min")
    pts["recurrence"] = (min(20, 5 * rec["count"]), f"{rec['count']} incident(s) on this service in 7 days"
                         + (f", repeated: {', '.join(x['category'] + ' ×' + str(x['count']) for x in rec['repeated'])}"
                            if rec["repeated"] else ""))
    factors = [{"key": k, "label": label, "max": mx, "points": pts[k][0], "reason": pts[k][1]}
               for k, label, mx, _rule in RISK_FACTORS]
    score = sum(f["points"] for f in factors)
    level, level_label = next((lv, lb) for floor, lv, lb in LEVELS if score >= floor)
    return {"score": score, "level": level, "level_label": level_label, "factors": factors}


def predictions(db: Session, window: int = 15, at: datetime | None = None) -> dict[str, Any]:
    if window not in WINDOWS:
        raise ValueError(f"window must be one of {sorted(WINDOWS)}")
    t = at or now()
    start = t - timedelta(minutes=window)
    th = get_thresholds(db)
    services = sorted(set(db.scalars(select(MetricSample.service).distinct()).all())
                      | set(db.scalars(select(MetricRollup.service).where(MetricRollup.minute >= start).distinct()).all()))
    active = db.scalars(select(Incident).where(Incident.status.in_(ACTIVE_STATUSES)).order_by(Incident.id)).all()
    out_services, anomalies, warnings = [], [], []
    for svc in services:
        series, source, count, restart = _series(db, svc, window, t)
        metrics = [analyse_metric(m, series[m], th[METRICS[m][0]], start, restart, WINDOWS[window][1])
                   for m in METRICS if series[m]]
        recent = _breaches(db, svc, th, t - INSTABILITY_LOOKBACK)
        rec = recurrence(db, svc, t)
        inc = next((i for i in active if i.service == svc), None)
        latest: dict[str, dict] = {}
        for ts, sigs in recent:
            if ts >= t - ANOMALY_LOOKBACK:
                for s in sigs:
                    latest[s.metric] = {"service": svc, "metric": s.metric, "ts": iso(ts), "value": s.value,
                                        "threshold": s.threshold, "message": s.message}
        for a in latest.values():
            anomalies.append({**a, "incident": {"id": inc.id, "code": inc.code} if inc else None})
        for m in metrics:
            if m["state"] == "rising":
                warnings.append({"service": svc, "metric": m["metric"], "label": m["label"],
                                 "eta": m["eta"], "summary": m["summary"]})
        out_services.append({"service": svc, "source": source, "samples": count, "metrics": metrics,
                             "restart_at": iso(restart),
                             "risk": risk(metrics, len(recent), rec), "recurrence": rec,
                             "active_incident": {"id": inc.id, "code": inc.code, "status": inc.status} if inc else None})
    out_services.sort(key=lambda s: -s["risk"]["score"])
    alerts = db.scalars(select(TimelineEvent).where(TimelineEvent.kind == "early_warning",
                                                    TimelineEvent.ts >= t - timedelta(hours=24))
                        .order_by(TimelineEvent.ts.desc()).limit(20)).all()
    return {
        "computed_at": iso(t), "window_min": window, "windows": sorted(WINDOWS), "method": METHOD,
        "risk_factors": [{"key": k, "label": label, "max": mx, "rule": rule} for k, label, mx, rule in RISK_FACTORS],
        "levels": [{"level": lv, "label": lb, "min_score": fl} for fl, lv, lb in LEVELS],
        "confirmed_incidents": [{"id": i.id, "code": i.code, "title": i.title, "service": i.service,
                                 "severity": i.severity, "status": i.status, "detected_at": iso(i.detected_at)}
                                for i in active],
        "anomalies": anomalies,
        "predicted_risks": warnings,
        "services": out_services,
        "early_warnings": [serialize_event(e) for e in alerts],
    }


def warn_due(db: Session, at: datetime | None = None) -> int:
    """Record an early-warning timeline event (not an incident) for each defensible crossing estimate within an hour.
    At most one per service and metric every 30 minutes. Returns how many were recorded."""
    t = at or now()
    p = predictions(db, 15, t)
    recent = db.scalars(select(TimelineEvent).where(TimelineEvent.kind == "early_warning",
                                                    TimelineEvent.ts >= t - WARN_REPEAT)).all()
    seen = {(e.data.get("service"), e.data.get("metric")) for e in recent}
    n = 0
    for w in p["predicted_risks"]:
        eta = w["eta"]
        if not eta or eta["minutes"] > WARN_WITHIN_MIN or (w["service"], w["metric"]) in seen:
            continue
        svc = next(s for s in p["services"] if s["service"] == w["service"])
        m = next(x for x in svc["metrics"] if x["metric"] == w["metric"])
        timeline(db, None, "early_warning", "system",
                 f"Predicted risk on {w['service']} (not an incident): {m['label']} {m['fit']['slope_text']} "
                 f"(R² {m['fit']['r2']:.2f}, {m['fit']['n']} points); at this rate it would reach "
                 f"{eta['threshold_text']} in about {mins(eta['minutes'])} ({_range_text(eta)}). "
                 "A trend estimate, not a certainty.",
                 service=w["service"], metric=w["metric"], eta_minutes=eta["minutes"], r2=m["fit"]["r2"], model=MODEL)
        n += 1
    return n
