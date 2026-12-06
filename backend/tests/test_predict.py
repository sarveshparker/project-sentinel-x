"""FIXORA phase 8: predictive risk from recorded trends. Statistics, roll-ups, the three-way separation, the
time-to-threshold rules, early warnings, the API and the Copilot tool. All data is seeded with explicit timestamps."""
import random
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.api.fixora import copilot_limiter
from app.copilot.service import budget
from app.database import engine, init_db, unit_of_work
from app.database.models import (
    Approval,
    Base,
    Incident,
    MetricRollup,
    MetricSample,
    RecoveryOperation,
    TimelineEvent,
)
from app.incidents.service import now
from app.predict.rollups import floor_minute, roll_up
from app.predict.service import predictions, warn_due
from app.predict.stats import linear_fit, percentile
from tests.conftest import OP, open_cpu_incident, sample
from tests.test_agent_allowlist import runner

SVC = "shopfront-api"


@pytest.fixture()
def db_only():
    """Fresh tables and no running app, so no background supervisor rolls up or alerts while a test runs."""
    Base.metadata.drop_all(engine)
    init_db()


def seed(values, minutes=14.0, every_s=5, svc=SVC, end=None):
    """Store one sample every `every_s` seconds for `minutes`, ending at `end` (default now). `values(m)` gets the
    minutes elapsed and returns metric overrides."""
    end = end or now()
    n = int(minutes * 60 / every_s)
    with unit_of_work() as db:
        for i in range(n):
            d = sample(**values(i * every_s / 60))
            d.pop("logs", None)
            db.add(MetricSample(service=svc, ts=end - timedelta(seconds=(n - i) * every_s), data=d))
    return end


def metric(p, name, svc=SVC):
    s = next(x for x in p["services"] if x["service"] == svc)
    return next(m for m in s["metrics"] if m["metric"] == name)


def service(p, svc=SVC):
    return next(x for x in p["services"] if x["service"] == svc)


# ---------------------------------------------------------------- statistics
def test_least_squares_and_percentile():
    f = linear_fit([0, 1, 2, 3, 4], [1, 3, 5, 7, 9])
    assert (f.slope, f.intercept, f.r2) == (2.0, 1.0, 1.0)
    flat = linear_fit([0, 1, 2, 3], [5, 5, 5, 5])
    assert flat.slope == 0 and flat.r2 == 0  # nothing to explain is not a "good fit"
    assert linear_fit([0, 1], [1, 2]) is None and linear_fit([2, 2, 2], [1, 2, 3]) is None
    assert percentile(list(range(1, 21)), 95) == 19 and percentile([7], 95) == 7


# ---------------------------------------------------------------- roll-ups
def test_rollups_summarise_each_completed_minute_once(db_only):
    base = floor_minute(now()) - timedelta(minutes=10)
    with unit_of_work() as db:
        for m in range(5):
            for k, s in enumerate((0, 20, 40)):
                db.add(MetricSample(service="svc-a", ts=base + timedelta(minutes=m, seconds=s),
                                    data={"cpu_percent": 10.0 * m + k, "health": "healthy"}))
    with unit_of_work() as db:
        assert roll_up(db, at=base + timedelta(minutes=5, seconds=1)) == 5
        assert roll_up(db, at=base + timedelta(minutes=5, seconds=1)) == 0  # idempotent
    with unit_of_work() as db:
        r = db.scalars(select(MetricRollup).where(MetricRollup.minute == base + timedelta(minutes=2))).one()
        assert r.samples == 3 and r.data["cpu_percent"] == {"min": 20.0, "avg": 21.0, "max": 22.0, "p95": 22.0}
        assert "memory_percent" not in r.data  # nothing recorded → nothing stored
        db.add(MetricSample(service="svc-a", ts=base + timedelta(minutes=7, seconds=5), data={"cpu_percent": 1.0}))
        db.add(MetricRollup(service="svc-a", minute=now() - timedelta(days=8), samples=1, data={}))
    with unit_of_work() as db:
        assert roll_up(db, at=base + timedelta(minutes=7, seconds=30)) == 0  # minute 7 is not complete yet
        assert roll_up(db, at=base + timedelta(minutes=8)) == 1  # minutes 5 and 6 had no samples: no rows
        assert db.scalar(select(func.count()).select_from(MetricRollup)) == 6  # the 8-day-old row was deleted


# ---------------------------------------------------------------- per-metric rules
def test_rising_trend_gets_a_time_to_threshold_with_a_range(db_only):
    rnd = random.Random(1)
    seed(lambda m: {"memory_percent": 10 + 3 * m + rnd.uniform(-0.5, 0.5)})
    p = pred()
    mem = metric(p, "memory_percent")
    assert mem["state"] == "rising" and mem["fit"]["r2"] > 0.95 and mem["fit"]["n"] >= 10
    eta = mem["eta"]
    assert 5 < eta["minutes"] < 11 and eta["low_minutes"] <= eta["minutes"] <= eta["high_minutes"]
    assert "not a certainty" in mem["summary"] and mem["projection"][-1]["value"] == 75.0
    assert [w["metric"] for w in p["predicted_risks"]] == ["memory_percent"]
    r = service(p)["risk"]
    assert r["level"] == "elevated" and next(f for f in r["factors"] if f["key"] == "trend")["points"] == 45
    assert sum(f["points"] for f in r["factors"]) == r["score"]
    assert p["anomalies"] == [] and p["confirmed_incidents"] == []  # a prediction is neither


def pred(window=15):
    with unit_of_work() as db:
        return predictions(db, window)  # plain dicts, safe to use after the session closes


def test_no_time_to_threshold_when_the_fit_is_weak(db_only):
    rnd = random.Random(2)
    seed(lambda m: {"memory_percent": 20 + 1.2 * m + rnd.uniform(-15, 15)})
    mem = metric(pred(), "memory_percent")
    assert mem["state"] == "rising" and mem["fit"]["r2"] < 0.6
    assert mem["eta"] is None and "R²" in mem["eta_note"] and mem["projection"] == []


def test_no_extrapolation_beyond_the_observed_span(db_only):
    seed(lambda m: {"memory_percent": 10 + 0.5 * m})  # would need ~2 h to reach 75 %; only 14 min observed
    mem = metric(pred(), "memory_percent")
    assert mem["state"] == "rising" and mem["eta"] is None and "does not extrapolate" in mem["eta_note"]


def test_stable_insufficient_and_above_threshold_states(db_only):
    rnd = random.Random(3)
    seed(lambda m: {"cpu_percent": 20 + rnd.uniform(-2, 2), "memory_percent": 80.0})
    p = pred()
    assert metric(p, "cpu_percent")["state"] == "stable" and metric(p, "cpu_percent")["eta"] is None
    mem = metric(p, "memory_percent")
    assert mem["state"] == "above_threshold" and "detected anomaly, not a prediction" in mem["summary"]
    assert any(a["metric"] == "memory_percent" for a in p["anomalies"])  # listed as an anomaly instead
    assert all(w["metric"] != "memory_percent" for w in p["predicted_risks"])

    Base.metadata.drop_all(engine)
    init_db()
    seed(lambda m: {"cpu_percent": 30 + 10 * m}, minutes=1.5)  # 1.5 min → 6 buckets of 15 s
    cpu = metric(pred(), "cpu_percent")
    assert cpu["state"] == "insufficient_data" and cpu["fit"] is None and cpu["eta"] is None


# Found in the live run: a flat stretch before the leak made the whole-window slope too low, and ±2 standard errors
# alone gave a range (9.0-9.8 min) that missed the real crossing (8.5 min).
def test_range_covers_an_accelerating_trend(db_only):
    rnd = random.Random(4)
    # the live run's shape: 2 min flat, then 8.5 min rising at 4 %/min (10.5 min of data in the 15 min window)
    end = seed(lambda m: {"memory_percent": (9 if m < 2 else 9 + 4 * (m - 2)) + rnd.uniform(-0.3, 0.3)}, minutes=10.5)
    mem = metric(pred(), "memory_percent")
    # The real series keeps rising at 4 %/min, so it reaches 75 % 18.5 min after it began: 8 min after `end`.
    # Estimates count from the last bucket's midpoint, so compare in those terms.
    last = datetime.fromisoformat(mem["points"][-1]["ts"])
    true_minutes = (end + timedelta(minutes=8) - last).total_seconds() / 60
    eta = mem["eta"]
    assert mem["state"] == "rising" and eta
    assert eta["low_minutes"] <= true_minutes <= (eta["high_minutes"] or float("inf")), (eta, true_minutes)


# Found in the live run: right after a recovery the line across the rise and the reset still said "rising".
def test_rise_then_reset_is_not_reported_as_rising(db_only):
    seed(lambda m: {"memory_percent": 10 + 6 * m if m < 10 else 9.0}, minutes=14)  # no uptime information
    p = pred()
    mem = metric(p, "memory_percent")
    assert mem["state"] in ("mixed", "falling", "stable") and mem["eta"] is None
    assert all(w["metric"] != "memory_percent" for w in p["predicted_risks"])


def test_only_data_since_a_restart_is_fitted(db_only):
    seed(lambda m: {"memory_percent": 10 + 5 * m if m < 13 else 9.0,
                    "uptime_s": 1000 + m * 60 if m < 13 else (m - 13) * 60})
    mem = metric(pred(), "memory_percent")
    assert mem["restart_at"] and mem["state"] == "insufficient_data" and "since the service restarted" in mem["summary"]
    assert mem["eta"] is None and len(mem["points"]) > 50  # the chart still shows the whole window


def test_recurrence_counts_last_seven_days(db_only):
    with unit_of_work() as db:
        for days in (0.1, 1, 2, 8):
            db.add(Incident(title="t", service=SVC, severity="medium", status="recovered", signals=[],
                            root_cause_category="cpu_saturation", detected_at=now() - timedelta(days=days)))
    seed(lambda m: {})
    s = service(pred())
    assert s["recurrence"]["count"] == 3 and s["recurrence"]["repeated"] == [{"category": "cpu_saturation", "count": 3}]
    assert next(f for f in s["risk"]["factors"] if f["key"] == "recurrence")["points"] == 15


def test_hour_window_reads_rollups(db_only):
    end = floor_minute(now())
    with unit_of_work() as db:
        for i in range(50):
            v = 20 + 0.8 * i
            db.add(MetricRollup(service=SVC, minute=end - timedelta(minutes=50 - i), samples=30,
                                data={"memory_percent": {"min": v - 1, "avg": v, "max": v + 1, "p95": v + 1}}))
    p = pred(60)
    s = service(p)
    assert s["source"] == "rollups" and s["samples"] == 1500
    mem = metric(p, "memory_percent")
    assert len(mem["points"]) == 50 and mem["state"] == "rising" and mem["eta"] is not None


def test_rollups_keep_uptime_so_restarts_are_seen(db_only):
    end = floor_minute(now())
    with unit_of_work() as db:
        for i in range(50):  # rising for 40 min, then a restart (uptime back to 0) and flat for 10 min
            v, up = (20 + 1.2 * i, 3000 + 60 * i) if i < 40 else (9.0, 60 * (i - 40))
            ts = end - timedelta(minutes=50 - i)
            for sec in (0, 30):
                db.add(MetricSample(service="svc-r", ts=ts + timedelta(seconds=sec),
                                    data={"memory_percent": v, "uptime_s": up + sec, "health": "healthy"}))
    with unit_of_work() as db:
        roll_up(db)
        assert db.scalars(select(MetricRollup).where(MetricRollup.service == "svc-r")).first().data["uptime_s"]["min"] >= 3000
    mem = metric(pred(60), "memory_percent", svc="svc-r")
    assert mem["restart_at"] and mem["state"] in ("stable", "insufficient_data") and mem["eta"] is None


# ---------------------------------------------------------------- early warnings
def test_early_warning_is_recorded_once_and_labelled(db_only):
    seed(lambda m: {"memory_percent": 10 + 3 * m})
    with unit_of_work() as db:
        assert warn_due(db) == 1
    with unit_of_work() as db:
        assert warn_due(db) == 0  # not repeated within 30 min
        [e] = db.scalars(select(TimelineEvent).where(TimelineEvent.kind == "early_warning")).all()
        assert e.incident_id is None and "not an incident" in e.message and "not a certainty" in e.message
        assert e.data["metric"] == "memory_percent" and db.scalar(select(func.count()).select_from(Incident)) == 0


def test_no_warning_without_a_defensible_estimate(db_only):
    seed(lambda m: {"memory_percent": 10 + 0.5 * m})
    with unit_of_work() as db:
        assert warn_due(db) == 0


# ---------------------------------------------------------------- API, separation, read-only, Copilot
def counts():
    with unit_of_work() as db:
        return tuple(db.scalar(select(func.count()).select_from(t)) for t in (Incident, RecoveryOperation, Approval))


def test_api_keeps_incidents_anomalies_and_predictions_apart(client):
    inc = open_cpu_incident(client)
    before = counts()
    body = client.get("/api/predictions").json()
    assert body["window_min"] == 15 and body["method"]["model"] == "trend-ols-v1"
    assert "do not mean a failure will happen" in body["method"]["disclaimer"]
    assert any("accuracy" in c for c in body["method"]["caveats"])
    assert [i["id"] for i in body["confirmed_incidents"]] == [inc["id"]]
    cpu = next(a for a in body["anomalies"] if a["metric"] == "cpu_percent" and a["service"] == SVC)
    assert cpu["incident"]["code"] == inc["code"]
    assert sum(r["max"] for r in body["risk_factors"]) == 100
    assert counts() == before  # reading predictions changes nothing
    assert client.get("/api/predictions?window=30").status_code == 422
    assert client.get("/api/predictions?window=60").status_code == 200


def test_copilot_reports_predictions_as_estimates(client):
    copilot_limiter.reset()
    budget.reset()
    before = counts()
    m = client.post("/api/copilot/ask", json={"question": "Is any service trending towards a problem?"}).json()["message"]
    assert "get_predicted_risks" in [t["name"] for t in m["tools"]]
    assert "do not mean a failure will happen" in m["content"] and "/predict" in [c["link"] for c in m["citations"]]
    assert counts() == before


def test_gradual_leak_is_an_allowlisted_demo_scenario(client):
    assert runner.validate({"action": "inject_failure", "target": "sentinel-demo-app",
                            "params": {"scenario": "gradual_leak"}}) is None
    assert client.post("/api/demo/inject-failure", headers=OP, json={"scenario": "gradual_leak"}).status_code == 202
