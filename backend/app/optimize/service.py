"""Resource optimisation (FIXORA phase 10). READ-ONLY: CODE HIRA never changes an allocation, a limit or an instance.
Every recommendation is a manual step for a person, and nothing here can apply it.

Data: the per-minute roll-ups (kept 7 days) of each service's CPU and memory, the allocation the service reports
(the demo app's memory budget: memory_mb ÷ memory_percent in its own telemetry) or that the operator configured
(CONTROL_PLANE_MEMORY_MB), incidents, and demo controls (failure injections, deploys).

Findings (each with its evidence, the rule that fired, a recommendation and the risks):
  overprovisioned_memory    peak memory below half the allocation for the window → a smaller allocation, keeping 50 %
                            headroom over the peak (at least 64 MB), rounded up to 64 MB; only if it saves ≥ 64 MB
  excessive_usage           a metric's minute average at or over its alert threshold in ≥ 10 % of observed minutes
  repeated_cpu_spikes       ≥ 3 separate episodes of CPU at or over its threshold
  memory_released_by_restart ≥ 2 restarts after which memory fell to half or less (and by ≥ 64 MB)
  idle_demo_service         no demo activity (incident, injection, deploy, recovery) for ≥ 6 h and CPU p95 ≤ 10 %

Savings are ESTIMATES: memory that a smaller allocation would free, and money only when a price is configured
(OPTIMIZE_PRICE_PER_GB_MONTH). VERIFIED savings are separate: an allocation decrease that CODE HIRA actually observed in
telemetry, followed by at least an hour of healthy operation at the new size.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from statistics import mean, median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import aware
from app.database.models import Deployment, Incident, MetricRollup, RecoveryOperation
from app.incidents.service import get_thresholds, iso, now
from app.monitoring.store import live
from app.predict.rollups import floor_minute
from app.predict.stats import percentile

WINDOWS = {60: "1 hour", 1440: "24 hours", 10080: "7 days"}
CONTROL_PLANE = "sentinel-control-plane"
MIN_MINUTES = 30
PEAK_SHARE = 0.5
HEADROOM = 1.5
MIN_EXTRA_MB = 64
STEP_MB = 64
MIN_SAVING_MB = 64
EXCESSIVE_SHARE = 0.10
SPIKE_EPISODES = 3
RESTART_DROP = 0.5
RESTART_MIN_MB = 64
RESTARTS_NEEDED = 2
IDLE_HOURS = 6
IDLE_CPU_P95 = 10.0
VERIFY_MINUTES = 60
SEGMENT_MIN = 10
HOURS_PER_MONTH = 730

METHOD = {
    "rules": [
        {"kind": "overprovisioned_memory", "label": "Over-provisioned memory",
         "rule": f"Peak memory below {PEAK_SHARE:.0%} of the allocation over at least {MIN_MINUTES} minutes of data. "
                 f"Suggested size: {HEADROOM:g}× the peak (at least peak + {MIN_EXTRA_MB} MB), rounded up to "
                 f"{STEP_MB} MB; shown only if it saves at least {MIN_SAVING_MB} MB."},
        {"kind": "excessive_usage", "label": "Excessive usage",
         "rule": f"A metric's minute average is at or over its alert threshold in at least {EXCESSIVE_SHARE:.0%} of "
                 "the observed minutes."},
        {"kind": "repeated_cpu_spikes", "label": "Repeated CPU spikes",
         "rule": f"At least {SPIKE_EPISODES} separate episodes (runs of minutes) with CPU at or over its threshold."},
        {"kind": "memory_released_by_restart", "label": "Memory only released by restarts",
         "rule": f"At least {RESTARTS_NEEDED} restarts after which memory fell to {RESTART_DROP:.0%} or less of what it "
                 f"was before (and by at least {RESTART_MIN_MB} MB)."},
        {"kind": "idle_demo_service", "label": "Idle demo service",
         "rule": f"No demo activity (incident, failure injection, deploy, recovery) for at least {IDLE_HOURS} h and "
                 f"CPU p95 at or under {IDLE_CPU_P95:g}%. Request counts are not used: all requests to the demo app "
                 "are the agent's own synthetic traffic."},
    ],
    "estimated": "Estimated savings are what a recommendation would free if you applied it and usage stayed like this "
                 "window. Money is shown only when OPTIMIZE_PRICE_PER_GB_MONTH is set, and is your price times the "
                 "memory, not a bill.",
    "verified": f"Verified savings are allocation decreases CODE HIRA actually observed in telemetry, followed by at "
                f"least {VERIFY_MINUTES} minutes at the new size with memory under its alert threshold and no memory "
                "incident. CODE HIRA never makes the change itself.",
    "disclaimer": "CODE HIRA never changes infrastructure. Every recommendation is a manual step for a person to "
                  "review and apply; nothing on this page can apply it.",
}


# ---------------------------------------------------------------- data
def _rows(db: Session, service: str, since: datetime) -> list[MetricRollup]:
    return list(db.scalars(select(MetricRollup).where(MetricRollup.service == service, MetricRollup.minute >= since)
                           .order_by(MetricRollup.minute)))


def _vals(rows: list[MetricRollup], metric: str, stat: str) -> list[float]:
    return [r.data[metric][stat] for r in rows if metric in (r.data or {})]


def _stats(avg: list[float], p95: list[float], mx: list[float], digits: int = 1) -> dict[str, float] | None:
    if not avg:
        return None
    return {"avg": round(mean(avg), digits), "p95": round(percentile(p95, 95), digits), "max": round(max(mx), digits)}


def _memory_mb(r: MetricRollup, alloc: float | None, derive: bool) -> dict[str, float] | None:
    d = r.data or {}
    if "memory_mb" in d:
        return d["memory_mb"]
    if derive and alloc and "memory_percent" in d:  # rows from before memory_mb was rolled up: % of the budget
        return {k: round(v * alloc / 100, 1) for k, v in d["memory_percent"].items()}
    return None


def _allocation(service: str, rows: list[MetricRollup]) -> dict[str, Any]:
    if service == settings.demo_service:
        refs = [r.data["memory_reference_mb"]["avg"] for r in rows if "memory_reference_mb" in (r.data or {})]
        if refs:
            return {"memory_mb": round(median(refs) / 8) * 8, "source": "the memory budget the demo app reports "
                    "(memory MB ÷ memory % in its telemetry, median over the window)"}
        s = live.latest.get(service) or {}
        if isinstance(s.get("memory_mb"), (int, float)) and (s.get("memory_percent") or 0) >= 0.5:
            return {"memory_mb": round(s["memory_mb"] * 100 / s["memory_percent"] / 8) * 8,
                    "source": "the memory budget in the latest telemetry"}
        return {"memory_mb": None, "source": "not reported yet"}
    if service == CONTROL_PLANE:
        if settings.control_plane_memory_mb:
            return {"memory_mb": settings.control_plane_memory_mb, "source": "CONTROL_PLANE_MEMORY_MB (set by you)"}
        return {"memory_mb": None, "source": "unknown: set CONTROL_PLANE_MEMORY_MB to the memory your host gives it"}
    return {"memory_mb": None, "source": "unknown"}


def _cpu_allocation(service: str) -> dict[str, Any]:
    if service == settings.demo_service:
        if live.agent.executor == "process":
            return {"cores": None, "note": "the demo app runs as a plain process without a CPU limit (process mode); "
                                           "CPU % is of one core"}
        return {"cores": None, "note": "the agent does not report the container's CPU limit, so no CPU resize is "
                                       "estimated"}
    return {"cores": None, "note": "not known to CODE HIRA; no CPU resize is estimated"}


def _price(mb: float, hours: float = HOURS_PER_MONTH) -> dict[str, Any] | None:
    p = settings.optimize_price_gb_month
    if not p or mb <= 0:
        return None
    return {"amount": round(mb / 1024 * p * hours / HOURS_PER_MONTH, 2), "currency": settings.optimize_currency,
            "per": "month" if hours == HOURS_PER_MONTH else f"{hours:.0f} h"}


def _runs(minutes: list[datetime]) -> list[list[datetime]]:
    runs: list[list[datetime]] = []
    for m in minutes:
        if runs and m - runs[-1][-1] <= timedelta(minutes=2):  # one quiet minute does not end an episode
            runs[-1].append(m)
        else:
            runs.append([m])
    return runs


# ---------------------------------------------------------------- one service
def _analyse(db: Session, service: str, since: datetime, window: int, th: dict, injections: list[dict],
             incidents: list[Incident]) -> tuple[dict, list[dict], list[dict], list[dict]]:
    rows = _rows(db, service, since)
    alloc = _allocation(service, rows)
    a_mb = alloc["memory_mb"]
    is_demo = service == settings.demo_service
    mem = [m for r in rows if (m := _memory_mb(r, a_mb, is_demo))]
    cpu = _stats(_vals(rows, "cpu_percent", "avg"), _vals(rows, "cpu_percent", "p95"), _vals(rows, "cpu_percent", "max"))
    mem_s = _stats([m["avg"] for m in mem], [m["p95"] for m in mem], [m["max"] for m in mem])
    n = len(rows)
    span_h = (aware(rows[-1].minute) - aware(rows[0].minute)).total_seconds() / 3600 + 1 / 60 if rows else 0
    summary = {
        "service": service, "minutes": n, "coverage": round(min(1.0, n / window), 3), "span_hours": round(span_h, 1),
        "first": iso(rows[0].minute) if rows else None, "last": iso(rows[-1].minute) if rows else None,
        "cpu": cpu, "memory_mb": mem_s, "allocation": alloc, "cpu_allocation": _cpu_allocation(service),
        "memory_share_of_allocation": round(mem_s["max"] / a_mb, 3) if mem_s and a_mb else None,
    }
    findings: list[dict] = []
    checks: list[dict] = []
    verified: list[dict] = []

    def check(kind: str, outcome: str, detail: str) -> None:
        checks.append({"service": service, "kind": kind, "outcome": outcome, "detail": detail})

    if n < MIN_MINUTES:
        check("all", "not_enough_data", f"{n} minute(s) of data in this window; at least {MIN_MINUTES} are needed.")
        return summary, findings, checks, verified
    svc_incidents = [i for i in incidents if i.service == service]
    mem_incidents = [i for i in svc_incidents if i.root_cause_category == "memory_exhaustion"]
    cpu_incidents = [i for i in svc_incidents if i.root_cause_category == "cpu_saturation"]

    # ---- over-provisioned memory
    if not a_mb:
        check("overprovisioned_memory", "unknown", f"The memory allocation is {alloc['source']}.")
    elif not mem_s:
        check("overprovisioned_memory", "not_enough_data", "No memory measurements in this window.")
    elif mem_s["max"] >= a_mb * PEAK_SHARE:
        check("overprovisioned_memory", "no_finding", f"Peak memory {mem_s['max']:.0f} MB is "
              f"{mem_s['max'] / a_mb:.0%} of the {a_mb:.0f} MB allocation (rule: under {PEAK_SHARE:.0%}).")
    else:
        rec = math.ceil(max(mem_s["max"] * HEADROOM, mem_s["max"] + MIN_EXTRA_MB) / STEP_MB) * STEP_MB
        saving = a_mb - rec
        if saving < MIN_SAVING_MB:
            check("overprovisioned_memory", "no_finding", f"Peak {mem_s['max']:.0f} MB of {a_mb:.0f} MB; with "
                  f"headroom the smallest safe size is {rec} MB, which saves under {MIN_SAVING_MB} MB.")
        else:
            risks = [f"The peak comes from {span_h:.1f} h of data; a busier period may need more memory.",
                     "Memory that grows over time (a leak) will reach a smaller limit sooner."]
            if is_demo:
                risks.append(f"The memory alert is {th['memory_percent']:.0f}% of the budget, so with {rec} MB it fires "
                             f"at {rec * th['memory_percent'] / 100:.0f} MB instead of "
                             f"{a_mb * th['memory_percent'] / 100:.0f} MB.")
            if mem_incidents:
                risks.append(f"{len(mem_incidents)} memory incident(s) on this service in the window.")
            findings.append({
                "kind": "overprovisioned_memory", "service": service, "impact": "saving",
                "title": f"{service}: memory allocation is about {a_mb / mem_s['max']:.0f}× its peak use",
                "evidence": [f"Allocation {a_mb:.0f} MB ({alloc['source']}).",
                             f"Memory over {n} minutes: average {mem_s['avg']:.0f} MB, p95 {mem_s['p95']:.0f} MB, "
                             f"peak {mem_s['max']:.0f} MB ({mem_s['max'] / a_mb:.0%} of the allocation)."],
                "recommendation": f"Consider an allocation of {rec} MB ({HEADROOM:g}× the peak, rounded up). "
                                  + ("For the demo app that is MEMORY_BUDGET_MB in agent/main.py and "
                                     "docker-compose.yml, then a restart." if is_demo else
                                     "Choose a smaller instance size with your host."),
                "estimated_savings": {"memory_mb": saving, "money": _price(saving), "counts_toward_total": True,
                                      "basis": f"{a_mb:.0f} MB now − {rec} MB suggested"},
                "risks": risks, "links": [{"label": "Live Monitoring", "href": "/monitoring"}],
            })

    # ---- excessive usage
    for metric, key, label, unit in (("cpu_percent", "cpu_percent", "CPU", "%"),
                                     ("memory_percent", "memory_percent", "Memory", "%")):
        if metric == "memory_percent" and not is_demo:
            continue  # the control plane's memory % is of the whole host, not of an allocation
        avgs = [(aware(r.minute), r.data[metric]["avg"]) for r in rows if metric in (r.data or {})]
        if not avgs:
            continue
        over = [m for m, v in avgs if v >= th[key]]
        share = len(over) / len(avgs)
        if share < EXCESSIVE_SHARE:
            check("excessive_usage", "no_finding", f"{label} average at or over {th[key]:.0f}{unit} in "
                  f"{len(over)} of {len(avgs)} minutes ({share:.0%}; rule: {EXCESSIVE_SHARE:.0%}).")
            continue
        caused = _injected(over, injections, ("cpu_hog",) if metric == "cpu_percent" else ("memory_leak", "gradual_leak"))
        findings.append({
            "kind": "excessive_usage", "service": service, "impact": "risk",
            "title": f"{service}: {label} at or over its alert threshold {share:.0%} of the time",
            "evidence": [f"{len(over)} of {len(avgs)} observed minutes had an average {label} of at least "
                         f"{th[key]:.0f}{unit}."]
                        + ([f"{caused} of those minutes followed a demo failure injection (caused on purpose)."]
                           if caused else []),
            "recommendation": "Find out what drives it before adding resources. If the load is genuine, a larger "
                              "allocation may be needed; if it is a runaway job or a leak, more resources only delay "
                              "the next incident.",
            "estimated_savings": None,
            "risks": ["Adding resources costs more and can hide a fault."],
            "links": [{"label": "Incidents", "href": "/incidents"}],
        })

    # ---- repeated CPU spikes
    hot = [aware(r.minute) for r in rows if "cpu_percent" in (r.data or {}) and r.data["cpu_percent"]["max"] >= th["cpu_percent"]]
    episodes = _runs(hot)
    if len(episodes) < SPIKE_EPISODES:
        check("repeated_cpu_spikes", "no_finding", f"{len(episodes)} CPU spike episode(s) at or over "
              f"{th['cpu_percent']:.0f}% (rule: {SPIKE_EPISODES} or more).")
    else:
        by_min = {aware(r.minute): r.data["cpu_percent"] for r in rows if "cpu_percent" in (r.data or {})}
        core_min = sum(by_min[m]["avg"] / 100 for ep in episodes for m in ep)
        caused = sum(1 for ep in episodes if _injected([ep[0]], injections, ("cpu_hog",)))
        findings.append({
            "kind": "repeated_cpu_spikes", "service": service, "impact": "efficiency",
            "title": f"{service}: {len(episodes)} separate CPU spikes",
            "evidence": [f"{len(episodes)} episodes with CPU at or over {th['cpu_percent']:.0f}%: "
                         + "; ".join(f"{iso(ep[0])[11:16]} UTC for {len(ep)} min (peak "
                                     f"{max(by_min[m]['max'] for m in ep):.0f}%)" for ep in episodes[-5:]) + "."]
                        + ([f"{len(cpu_incidents)} CPU-saturation incident(s) in the window."] if cpu_incidents else [])
                        + ([f"{caused} of the spikes started within 3 minutes of a demo cpu_hog injection, so they "
                            "were caused on purpose."] if caused else []),
            "recommendation": "Find the recurring workload and limit it (schedule it off-peak, cap its concurrency, or "
                              "make it incremental). Restarting each time only resets it.",
            "estimated_savings": {"cpu_core_minutes": round(core_min, 1), "money": None, "counts_toward_total": False,
                                  "basis": "CPU time used during the spikes (sum of minute averages; % of one core)"},
            "risks": ["Some spikes may be legitimate peaks; limiting them could slow real work."],
            "links": [{"label": "Knowledge: CPU saturation", "href": "/knowledge?q=cpu%20saturation"}],
        })

    # ---- memory released only by restarts
    if not mem:
        check("memory_released_by_restart", "not_enough_data", "No memory measurements in MB in this window.")
    else:
        released = _restart_drops(rows, a_mb, is_demo)
        if len(released) < RESTARTS_NEEDED:
            check("memory_released_by_restart", "no_finding", f"{len(released)} restart(s) released a large part of "
                  f"memory (rule: {RESTARTS_NEEDED} or more).")
        else:
            caused = sum(1 for x in released if _injected([x["before_at"]], injections, ("memory_leak", "gradual_leak"),
                                                          within=timedelta(minutes=30)))
            held = round(mean(x["before_mb"] - x["after_mb"] for x in released))
            findings.append({
                "kind": "memory_released_by_restart", "service": service, "impact": "efficiency",
                "title": f"{service}: memory came back only after {len(released)} restarts",
                "evidence": [f"Restart at {x['at'][11:16]} UTC: {x['before_mb']:.0f} MB before, "
                             f"{x['after_mb']:.0f} MB after." for x in released[-4:]]
                            + ([f"{len(mem_incidents)} memory incident(s) in the window."] if mem_incidents else [])
                            + ([f"{caused} of these followed a demo memory-leak injection (caused on purpose)."]
                               if caused else []),
                "recommendation": "Memory that only a restart gives back points to a leak. Fix the code that holds it "
                                  "(for the demo app, the session cache) rather than restarting or adding memory.",
                "estimated_savings": {"memory_mb": held, "money": None, "counts_toward_total": False,
                                      "basis": "average memory released by those restarts (held until the restart)"},
                "risks": ["A restart drops in-memory state and causes a few seconds of downtime each time."],
                "links": [{"label": "Knowledge: memory", "href": "/knowledge?q=memory"}],
            })

    # ---- idle demo service
    if is_demo:
        last = _last_activity(db)
        idle_h = (now() - last).total_seconds() / 3600 if last else span_h
        idle_rows = [r for r in rows if not last or aware(r.minute) >= last]
        p95 = percentile(_vals(idle_rows, "cpu_percent", "p95"), 95) if idle_rows else None
        if idle_h < IDLE_HOURS or p95 is None:
            check("idle_demo_service", "no_finding", (f"Last demo activity {_ago(idle_h)} ago" if last else
                  "No demo activity recorded") + f" (rule: {IDLE_HOURS} h without activity).")
        elif p95 > IDLE_CPU_P95:
            check("idle_demo_service", "no_finding", f"No demo activity for {_ago(idle_h)}, but CPU p95 is "
                  f"{p95:.0f}% (rule: at most {IDLE_CPU_P95:g}%).")
        else:
            hours = len(idle_rows) / 60  # minutes it was actually running; gaps (stack switched off) cost nothing
            findings.append({
                "kind": "idle_demo_service", "service": service, "impact": "saving",
                "title": f"{service}: idle for {_ago(idle_h)}",
                "evidence": [f"Last demo activity (incident, injection, deploy or recovery): "
                             f"{iso(last)[:16].replace('T', ' ') + ' UTC' if last else 'none recorded'}.",
                             f"Running for {hours:.1f} h of that time (minutes with telemetry); CPU p95 {p95:.1f}%.",
                             "Every request it served came from the agent's synthetic traffic; there are no real users."],
                "recommendation": "When you are not demoing, stop the agent (it also stops the demo app) and start it "
                                  "again before the next demo.",
                "estimated_savings": {"memory_mb_hours": round(a_mb * hours), "money": _price(a_mb, hours),
                                      "counts_toward_total": False,
                                      "basis": f"{a_mb:.0f} MB allocation × {hours:.1f} h running while idle"}
                if a_mb else None,
                "risks": ["While stopped, CODE HIRA cannot detect or recover anything on it, and the dashboard shows "
                          "the agent offline."],
                "links": [{"label": "Failure Injection Lab", "href": "/lab"}],
            })

        verified = _verified(rows, svc_incidents, th["memory_percent"])
    return summary, findings, checks, verified


def _injected(minutes: list[datetime], injections: list[dict], scenarios: tuple[str, ...],
              within: timedelta = timedelta(minutes=3)) -> int:
    # Roll-ups are stamped with the start of their minute, so compare with the minute the injection happened in:
    # a spike in the 03:11 roll-up can come from an injection at 03:11:10.
    return sum(1 for m in minutes if any(i["scenario"] in scenarios and timedelta(0) <= m - floor_minute(i["at"]) <= within
                                         for i in injections))


def _restart_drops(rows: list[MetricRollup], alloc: float | None, derive: bool) -> list[dict]:
    out = []
    for i in range(1, len(rows)):
        prev, cur = rows[i - 1].data or {}, rows[i].data or {}
        # Uptime only grows between restarts, so a minute's lowest uptime is its first sample unless the process
        # restarted during that minute. Comparing lowest with lowest counts a mid-minute restart once, not again in
        # the following minute (whose lowest uptime is still below the previous minute's pre-restart highest).
        if "uptime_s" not in prev or "uptime_s" not in cur or cur["uptime_s"]["min"] >= prev["uptime_s"]["min"]:
            continue
        before = [m["max"] for r in rows[max(0, i - 5):i] if (m := _memory_mb(r, alloc, derive))]
        after = [m["avg"] for r in rows[i + 1:i + 4] if (m := _memory_mb(r, alloc, derive))]
        if not before or not after:
            continue
        b, a = max(before), mean(after)
        if a <= b * RESTART_DROP and b - a >= RESTART_MIN_MB:
            out.append({"at": iso(rows[i].minute), "before_at": aware(rows[i - 1].minute),
                        "before_mb": round(b, 1), "after_mb": round(a, 1)})
    return out


def _last_activity(db: Session) -> datetime | None:
    times = [db.scalar(select(Incident.detected_at).order_by(Incident.detected_at.desc()).limit(1)),
             db.scalar(select(RecoveryOperation.queued_at).order_by(RecoveryOperation.queued_at.desc()).limit(1)),
             db.scalar(select(Deployment.created_at).order_by(Deployment.created_at.desc()).limit(1))]
    times = [aware(t) for t in times if t is not None]
    return max(times) if times else None


def _ago(hours: float) -> str:
    return f"{hours * 60:.0f} min" if hours < 1 else f"{hours:.1f} h" if hours < 48 else f"{hours / 24:.1f} days"


def _verified(rows: list[MetricRollup], incidents: list[Incident], mem_threshold: float) -> list[dict]:
    """Allocation decreases observed in telemetry, and whether the service then ran healthy at the new size."""
    segs: list[dict] = []
    for r in rows:
        ref = (r.data or {}).get("memory_reference_mb")
        if not ref:
            continue
        v = round(ref["avg"] / 16) * 16
        if segs and abs(v - segs[-1]["mb"]) <= segs[-1]["mb"] * 0.05:
            segs[-1]["rows"].append(r)
        else:
            segs.append({"mb": v, "rows": [r]})
    segs = [s for s in segs if len(s["rows"]) >= SEGMENT_MIN]
    out = []
    for old, new in zip(segs, segs[1:]):
        if new["mb"] >= old["mb"]:
            continue
        at = aware(new["rows"][0].minute)
        peak_pct = max((r.data["memory_percent"]["max"] for r in new["rows"] if "memory_percent" in r.data), default=None)
        mem_inc = [i.code for i in incidents if i.root_cause_category == "memory_exhaustion" and aware(i.detected_at) >= at]
        minutes = len(new["rows"])
        status = ("not_verified" if mem_inc or (peak_pct is not None and peak_pct >= mem_threshold) else
                  "verified" if minutes >= VERIFY_MINUTES else "measuring")
        out.append({"from_mb": old["mb"], "to_mb": new["mb"], "saved_mb": old["mb"] - new["mb"], "at": iso(at),
                    "minutes_measured": minutes, "peak_memory_percent": peak_pct, "memory_incidents": mem_inc,
                    "status": status, "money": _price(old["mb"] - new["mb"]) if status == "verified" else None})
    return out


# ---------------------------------------------------------------- everything
def optimize(db: Session, window: int = 1440) -> dict[str, Any]:
    since = now() - timedelta(minutes=window)
    th = get_thresholds(db)
    injections = [{"scenario": (op.params or {}).get("scenario"), "at": aware(op.queued_at)} for op in db.scalars(
        select(RecoveryOperation).where(RecoveryOperation.action == "inject_failure",
                                        RecoveryOperation.queued_at >= since - timedelta(minutes=30)))]
    incidents = list(db.scalars(select(Incident).where(Incident.detected_at >= since)))
    services = sorted(set(db.scalars(select(MetricRollup.service).where(MetricRollup.minute >= since).distinct()))
                      | set(live.latest), key=lambda s: (s != settings.demo_service, s))
    summaries, findings, checks, verified = [], [], [], []
    for svc in services:
        s, f, c, v = _analyse(db, svc, since, window, th, injections, incidents)
        summaries.append(s)
        findings += f
        checks += c
        verified += [{**x, "service": svc} for x in v]
    total_mb = sum(f["estimated_savings"]["memory_mb"] for f in findings
                   if f["estimated_savings"] and f["estimated_savings"].get("counts_toward_total"))
    ver_mb = sum(x["saved_mb"] for x in verified if x["status"] == "verified")
    order = {"saving": 0, "risk": 1, "efficiency": 2}
    findings.sort(key=lambda f: (order[f["impact"]], f["service"]))
    return {
        "computed_at": iso(now()), "window_min": window, "windows": WINDOWS,
        "services": summaries, "findings": findings, "checks": checks,
        "estimated": {"memory_mb": total_mb, "money": _price(total_mb),
                      "note": "If every allocation recommendation were applied and usage stayed like this window."},
        "verified": {"items": verified, "memory_mb": ver_mb, "money": _price(ver_mb),
                     "note": "No allocation change has been observed, so nothing is verified. CODE HIRA never changes "
                             "allocations itself." if not verified else METHOD["verified"]},
        "pricing": {"configured": bool(settings.optimize_price_gb_month),
                    "price_gb_month": settings.optimize_price_gb_month, "currency": settings.optimize_currency,
                    "note": "Set OPTIMIZE_PRICE_PER_GB_MONTH to what you pay per GB of memory per month to see money "
                            "estimates." if not settings.optimize_price_gb_month else
                            "Your configured price; estimates only, not a bill."},
        "thresholds": {"cpu_percent": th["cpu_percent"], "memory_percent": th["memory_percent"]},
        "method": METHOD,
    }
