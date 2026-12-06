"""FIXORA phase 10: resource optimisation. Every rule, estimated vs verified savings, pricing only when configured,
the API and the Copilot tool. Roll-ups are seeded directly, one row per minute, with known values."""
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.config import _opt_float, settings
from app.copilot.deterministic import compose, plan
from app.copilot.tools import run_tool
from app.database import engine, init_db, unit_of_work
from app.database.models import Approval, AuditLog, Base, Incident, MetricRollup, RecoveryOperation
from app.incidents.service import now
from app.monitoring.store import live
from app.optimize.service import optimize
from app.predict.rollups import floor_minute, summarise

SVC = "shopfront-api"
CP = "sentinel-control-plane"


@pytest.fixture()
def db_only(monkeypatch):
    Base.metadata.drop_all(engine)
    init_db()
    live.reset()
    monkeypatch.setattr(settings, "optimize_price_gb_month", None)
    monkeypatch.setattr(settings, "control_plane_memory_mb", None)
    yield
    live.reset()


def seed(minutes, fn, svc=SVC, end_ago=1):
    """One roll-up per minute ending `end_ago` minutes ago. fn(i) returns {metric: value} (min=avg=max=p95)."""
    end = floor_minute(now()) - timedelta(minutes=end_ago)
    with unit_of_work() as db:
        for i in range(minutes):
            vals = fn(i)
            db.add(MetricRollup(service=svc, minute=end - timedelta(minutes=minutes - 1 - i), samples=30,
                                data={k: {"min": v, "avg": v, "max": v, "p95": v} for k, v in vals.items()}))


def demo(mem_mb=50.0, cpu=3.0, budget=512.0, uptime=None):
    return {"cpu_percent": cpu, "memory_mb": mem_mb, "memory_percent": round(mem_mb / budget * 100, 2),
            "memory_reference_mb": budget, **({"uptime_s": uptime} if uptime is not None else {})}


def run(window=1440):
    with unit_of_work() as db:
        return optimize(db, window)


def findings(o, kind, svc=SVC):
    return [f for f in o["findings"] if f["kind"] == kind and f["service"] == svc]


def check(o, kind, svc=SVC):
    return next(c for c in o["checks"] if c["kind"] == kind and c["service"] == svc)


def test_rollups_keep_memory_mb_and_the_allocation_it_is_measured_against():
    s = summarise([{"memory_mb": 51.2, "memory_percent": 10.0, "request_rate": 6.0},
                   {"memory_mb": 52.0, "memory_percent": 0.1}])  # too small a % to divide by reliably
    assert s["memory_reference_mb"]["avg"] == 512.0 and s["memory_mb"]["max"] == 52.0 and s["request_rate"]


def test_optional_numbers_from_env_are_ignored_when_invalid(monkeypatch):
    for bad in ("", "abc", "-3", "0", "nan", "inf"):
        monkeypatch.setenv("X_PRICE", bad)
        assert _opt_float("X_PRICE") is None
    monkeypatch.setenv("X_PRICE", " 4.5 ")
    assert _opt_float("X_PRICE") == 4.5


# ---------------------------------------------------------------- over-provisioned memory
def test_overprovisioned_memory_is_estimated_with_headroom_and_no_money_without_a_price(db_only):
    seed(120, lambda i: demo(mem_mb=50.0))
    o = run()
    (f,) = findings(o, "overprovisioned_memory")
    assert "Consider an allocation of 128 MB" in f["recommendation"]  # 1.5x 50 < 50 + 64 → 114 → rounded to 128
    assert f["estimated_savings"] == {"memory_mb": 384, "money": None, "counts_toward_total": True,
                                      "basis": "512 MB now − 128 MB suggested"}
    assert any("fires at 96 MB instead of 384 MB" in r for r in f["risks"])
    assert o["estimated"]["memory_mb"] == 384 and o["estimated"]["money"] is None
    assert o["verified"]["memory_mb"] == 0 and o["verified"]["items"] == []
    assert not o["pricing"]["configured"]


def test_money_appears_only_with_a_configured_price(db_only, monkeypatch):
    monkeypatch.setattr(settings, "optimize_price_gb_month", 10.0)
    monkeypatch.setattr(settings, "optimize_currency", "EUR")
    seed(120, lambda i: demo(mem_mb=50.0))
    o = run()
    assert o["estimated"]["money"] == {"amount": 3.75, "currency": "EUR", "per": "month"}  # 384/1024 GB × 10


def test_a_high_peak_or_too_little_data_gives_no_recommendation(db_only):
    seed(120, lambda i: demo(mem_mb=300.0 if i == 60 else 50.0))
    o = run()
    assert not findings(o, "overprovisioned_memory")
    assert check(o, "overprovisioned_memory")["outcome"] == "no_finding"
    assert "59%" in check(o, "overprovisioned_memory")["detail"]

    Base.metadata.drop_all(engine)
    init_db()
    seed(20, lambda i: demo(mem_mb=50.0))
    o = run()
    assert o["findings"] == [] and check(o, "all")["outcome"] == "not_enough_data"


def test_control_plane_allocation_only_from_configuration(db_only, monkeypatch):
    seed(90, lambda i: {"cpu_percent": 1.0, "memory_mb": 60.0, "memory_percent": 0.4}, svc=CP)
    o = run()
    assert check(o, "overprovisioned_memory", CP)["outcome"] == "unknown"
    monkeypatch.setattr(settings, "control_plane_memory_mb", 512.0)
    (f,) = findings(run(), "overprovisioned_memory", CP)
    assert "CONTROL_PLANE_MEMORY_MB" in f["evidence"][0] and f["estimated_savings"]["memory_mb"] == 384


# ---------------------------------------------------------------- usage patterns
def test_excessive_usage_and_demo_injections_are_named(db_only):
    seed(100, lambda i: demo(cpu=92.0 if 40 <= i < 60 else 4.0))
    with unit_of_work() as db:
        db.add(RecoveryOperation(action="inject_failure", target="demo", params={"scenario": "cpu_hog"},
                                 requested_by="op", status="succeeded",
                                 queued_at=floor_minute(now()) - timedelta(minutes=62)))
    o = run()
    (f,) = findings(o, "excessive_usage")
    assert "20 of 100 observed minutes" in f["evidence"][0]
    assert f["estimated_savings"] is None
    assert any("caused on purpose" in e for e in f["evidence"])


def test_repeated_cpu_spikes_count_separate_episodes(db_only):
    def cpu(i):  # three episodes; the first has one quiet minute inside it, which does not split it
        return demo(cpu=95.0 if i in (10, 11, 13, 40, 41, 70) else 3.0)
    seed(100, cpu)
    (f,) = findings(run(), "repeated_cpu_spikes")
    assert f["title"].endswith("3 separate CPU spikes")
    assert f["estimated_savings"]["cpu_core_minutes"] == round(0.95 * 6, 1)
    assert f["estimated_savings"]["counts_toward_total"] is False

    Base.metadata.drop_all(engine)
    init_db()
    seed(100, lambda i: demo(cpu=95.0 if i in (10, 40) else 3.0))
    o = run()
    assert not findings(o, "repeated_cpu_spikes") and "2 CPU spike episode(s)" in check(o, "repeated_cpu_spikes")["detail"]


def test_memory_released_only_by_restarts(db_only):
    def leak(i):  # grows to 400 MB, restart at minutes 40 and 80 (uptime goes down)
        seg = i % 40
        return demo(mem_mb=50.0 + seg * 9, uptime=60.0 + seg * 60)
    seed(120, leak)
    (f,) = findings(run(), "memory_released_by_restart")
    assert f["title"].endswith("after 2 restarts")
    assert f["estimated_savings"]["memory_mb"] > 300 and f["estimated_savings"]["counts_toward_total"] is False


def test_spikes_from_injections_seconds_into_their_minute_are_named(db_only):
    """Live run: roll-ups are stamped 03:11:00, the cpu_hog was injected at 03:11:10. That is still caused on purpose."""
    seed(100, lambda i: demo(cpu=95.0 if i in (20, 50, 80) else 3.0))
    end = floor_minute(now()) - timedelta(minutes=1)
    with unit_of_work() as db:
        for i in (20, 50, 80):
            db.add(RecoveryOperation(action="inject_failure", target="demo", params={"scenario": "cpu_hog"}, requested_by="op",
                                     status="succeeded", queued_at=end - timedelta(minutes=99 - i) + timedelta(seconds=10)))
    (f,) = findings(run(), "repeated_cpu_spikes")
    assert any(e.startswith("3 of the spikes") and "caused on purpose" in e for e in f["evidence"])


def test_a_restart_in_the_middle_of_a_minute_counts_once(db_only):
    """Live run: one restart at hh:mm:50 lowered the next minute's lowest uptime below the previous minute's highest
    too, so it was counted twice. Rows here carry real min/max uptimes per minute."""
    end = floor_minute(now()) - timedelta(minutes=1)
    rows, up, mem = [], 0.0, 50.0
    for i in range(60):
        lo, hi, restart = up, up + 58, i in (25, 45)
        if restart:  # restarts 50 s into this minute: the minute holds high uptimes, then near-zero ones
            lo, hi, mem_hi, up = 2.0, up + 50, mem, 10.0
            mem = 50.0
        else:
            up += 60
            mem = min(mem + 15, 400)
            mem_hi = mem
        rows.append((i, {"uptime_s": {"min": lo, "avg": (lo + hi) / 2, "max": hi, "p95": hi},
                         "memory_mb": {"min": 50.0, "avg": mem, "max": mem_hi, "p95": mem_hi},
                         "memory_percent": {"min": 9.8, "avg": mem / 5.12, "max": mem_hi / 5.12, "p95": mem_hi / 5.12},
                         "memory_reference_mb": {"min": 512.0, "avg": 512.0, "max": 512.0, "p95": 512.0},
                         "cpu_percent": {"min": 2.0, "avg": 3.0, "max": 4.0, "p95": 4.0}}))
    with unit_of_work() as db:
        for i, data in rows:
            db.add(MetricRollup(service=SVC, minute=end - timedelta(minutes=59 - i), samples=30, data=data))
    (f,) = findings(run(), "memory_released_by_restart")
    assert f["title"].endswith("after 2 restarts"), f["title"]
    assert len([e for e in f["evidence"] if e.startswith("Restart at")]) == 2


def test_idle_demo_service_and_recent_activity(db_only):
    seed(7 * 60, lambda i: demo(cpu=2.0))
    o = run()
    (f,) = findings(o, "idle_demo_service")
    assert f["estimated_savings"]["memory_mb_hours"] == round(512 * 7)
    assert any("synthetic traffic" in e for e in f["evidence"])
    assert o["estimated"]["memory_mb"] == 384  # the idle estimate is shown, but not added to the allocation total

    with unit_of_work() as db:
        db.add(Incident(title="CPU saturation", service=SVC, severity="high", status="recovered",
                        detected_at=now() - timedelta(hours=1)))
    o = run()
    assert not findings(o, "idle_demo_service")
    assert "Last demo activity 1.0 h ago" in check(o, "idle_demo_service")["detail"]


def test_idle_savings_count_only_minutes_the_service_was_running(db_only):
    seed(60, lambda i: demo(cpu=2.0), end_ago=7 * 60)  # an hour of data, then the stack was off for 6 hours
    seed(60, lambda i: demo(cpu=2.0))
    (f,) = findings(run(), "idle_demo_service")
    assert f["estimated_savings"]["memory_mb_hours"] == 512 * 2
    assert any("Running for 2.0 h" in e for e in f["evidence"])


# ---------------------------------------------------------------- verified savings
@pytest.mark.parametrize("after_minutes, incident, status", [(90, False, "verified"), (30, False, "measuring"),
                                                              (90, True, "not_verified")])
def test_verified_savings_need_an_observed_decrease_and_healthy_time_after(db_only, after_minutes, incident, status):
    seed(80 + after_minutes, lambda i: demo(mem_mb=50.0, budget=512.0 if i < 80 else 384.0))
    if incident:
        with unit_of_work() as db:
            db.add(Incident(title="Memory pressure", service=SVC, severity="high", status="recovered",
                            root_cause_category="memory_exhaustion", detected_at=now() - timedelta(minutes=10)))
    o = run()
    (v,) = o["verified"]["items"]
    assert (v["from_mb"], v["to_mb"], v["saved_mb"], v["status"]) == (512, 384, 128, status)
    assert o["verified"]["memory_mb"] == (128 if status == "verified" else 0)


# ---------------------------------------------------------------- API and Copilot
def test_api_is_read_only_and_validates_the_window(client):
    seed(60, lambda i: demo(mem_mb=50.0))

    def counts():
        with unit_of_work() as db:
            return [db.scalar(select(func.count()).select_from(m)) for m in (Approval, RecoveryOperation, AuditLog)]

    before = counts()
    for w in (60, 1440, 10080):
        r = client.get(f"/api/optimize?window={w}")
        assert r.status_code == 200 and r.json()["method"]["disclaimer"].startswith("CODE HIRA never changes")
    assert counts() == before
    assert client.get("/api/optimize?window=30").status_code == 422
    assert client.post("/api/optimize", json={}).status_code == 405


def test_copilot_reports_estimates_and_verified_savings_apart(db_only):
    seed(120, lambda i: demo(mem_mb=50.0))
    assert ("get_optimization", {"window": 1440}) in plan("Are we wasting any resources?")
    with unit_of_work() as db:
        (found,) = run_tool(db, "get_optimization", {"window": 1440})
    text = compose("Are we wasting any resources?", [{"ref": "C1", "kind": found.kind, "data": found.data}], [])
    assert "CODE HIRA never changes infrastructure" in text and "Estimated: 384 MB" in text
    assert "Verified savings: 0 MB" in text and "OPTIMIZE_PRICE_PER_GB_MONTH" in text
