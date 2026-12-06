"""FIXORA phase 6: reproducible incident priority. Exact rules, boundaries, ranking, API and Copilot explanation."""
from datetime import timedelta

from sqlalchemy import func, select

from app.api.fixora import copilot_limiter
from app.copilot.service import budget
from app.database import unit_of_work
from app.database.models import Approval, Incident, RecoveryOperation
from app.incidents.service import now
from app.priority.scoring import FACTORS, classify, score
from tests.conftest import open_cpu_incident

BASE = {"severity": "critical", "service": "shopfront-api", "affected": ["shopfront-api", "checkout", "payments-provider"],
        "status": "awaiting_approval", "minutes_open": 12, "recommended_action": "restart_container",
        "confidence": 0.8, "failed_attempts": 0, "signals": {"health": "down"}}


def pts(result, key):
    return next(f["points"] for f in result["factors"] if f["key"] == key)


# ---------------------------------------------------------------- the pure function
def test_weights_add_up_to_100():
    assert sum(mx for _k, _l, mx, _r in FACTORS) == 100


def test_score_is_reproducible_and_explained():
    a, b = score(dict(BASE)), score(dict(BASE))
    assert a == b
    # 25 severity + 9 affected + 15 criticality + 20 down + (12 + 2 age) urgency + 2 allowlisted action
    assert [pts(a, k) for k in ("severity", "affected", "criticality", "customer", "urgency", "complexity")] == \
        [25, 9, 15, 20, 14, 2]
    assert a["score"] == 85 == sum(f["points"] for f in a["factors"]) and a["class"] == "P1"
    assert len(a["reasons"]) == 3 and all(f["reason"] for f in a["factors"])


def test_class_boundaries():
    assert [classify(x)[0] for x in (100, 70, 69, 50, 49, 30, 29, 0)] == ["P1", "P1", "P2", "P2", "P3", "P3", "P4", "P4"]


def test_customer_impact_rules():
    def cust(signals, service="shopfront-api"):
        return pts(score({**BASE, "service": service, "signals": signals}), "customer")
    assert cust({}) == 4  # resource pressure only
    assert cust({"health": "degraded"}) == 8
    assert cust({"latency": True}) == 10
    assert cust({"error_rate": 0.10}) == 10  # 6 + 14 x 0.10/0.35
    assert cust({"error_rate": 0.60, "latency": True}) == 20  # capped at 35%
    assert cust({"health": "down", "error_rate": 0.05}) == 20
    assert cust({"health": "down"}, service="sentinel-database") == 0  # not customer-facing
    r = score({**BASE, "service": "unknown-svc"})
    assert pts(r, "customer") == 0 and pts(r, "criticality") == 0  # unknown is never assumed


def test_urgency_and_complexity_rules():
    assert pts(score({**BASE, "status": "recovery_failed", "minutes_open": 60}), "urgency") == 15  # capped
    assert pts(score({**BASE, "status": "verifying", "minutes_open": 0}), "urgency") == 4
    assert pts(score({**BASE, "status": "recovered"}), "urgency") == 0
    assert pts(score({**BASE, "recommended_action": None}), "complexity") == 5
    assert pts(score({**BASE, "recommended_action": "rollback_deployment"}), "complexity") == 2
    assert pts(score({**BASE, "recommended_action": "manual_investigation", "failed_attempts": 2}), "complexity") == 10
    assert pts(score({**BASE, "confidence": 0.3}), "complexity") == 3
    assert pts(score({**BASE, "affected": [f"c{i}" for i in range(9)]}), "affected") == 15  # capped


# ---------------------------------------------------------------- API
def counts():
    with unit_of_work() as db:
        return (db.scalar(select(func.count()).select_from(RecoveryOperation)),
                db.scalar(select(func.count()).select_from(Approval)))


def test_priority_api_for_a_live_incident(client):
    inc = open_cpu_incident(client)
    before = counts()
    body = client.get("/api/priority").json()
    assert body["model"] == "priority-v1" and sum(w["max"] for w in body["weights"]) == 100
    [row] = body["incidents"]
    assert row["rank"] == 1 and row["incident"]["id"] == inc["id"]
    assert score(row["facts"]) == {k: row[k] for k in ("score", "class", "class_label", "factors", "reasons")}
    assert "shopfront-api" in row["affected_services"]
    assert "approve 'Restart the demo application container'" in row["recommended_response"]
    assert "Nothing runs without that approval" in row["recommended_response"]
    assert counts() == before  # reading priority changes nothing


def make(**over):
    with unit_of_work() as db:
        fields = dict(title="t", service="shopfront-api", severity="medium", status="open", signals=[],
                      detected_at=now() - timedelta(minutes=1))
        i = Incident(**{**fields, **over})
        db.add(i)
        db.flush()
        return i.id


def test_ranking_order_and_scope(client):
    low = make(severity="low", signals=[{"metric": "cpu_percent", "kind": "threshold", "value": 90, "threshold": 85,
                                         "message": "cpu"}])
    high = make(severity="critical", signals=[{"metric": "health", "kind": "threshold", "value": "down",
                                               "threshold": "healthy", "message": "down"}])
    older = make(severity="low", detected_at=now() - timedelta(minutes=2), signals=[
        {"metric": "cpu_percent", "kind": "threshold", "value": 90, "threshold": 85, "message": "cpu"}])
    done = make(severity="critical", status="recovered", resolved_at=now())
    rows = client.get("/api/priority").json()["incidents"]
    ids = [r["incident"]["id"] for r in rows]
    assert ids[0] == high and done not in ids
    assert ids.index(older) < ids.index(low)  # equal score → the older incident first
    rows = client.get("/api/priority?scope=all").json()["incidents"]
    closed = next(r for r in rows if r["incident"]["id"] == done)
    assert next(f for f in closed["factors"] if f["key"] == "urgency")["points"] == 0
    assert closed["recommended_response"].startswith("Resolved")
    assert closed["investigation_order"]["steps"] == []
    assert client.get("/api/priority?scope=everything").status_code == 422


# ---------------------------------------------------------------- Copilot explains, never changes
def test_copilot_explains_priority(client):
    copilot_limiter.reset()
    budget.reset()
    open_cpu_incident(client)
    before = counts()
    m = client.post("/api/copilot/ask", json={"question": "Which incident should we handle first, and why?"}).json()["message"]
    assert m["tools"][0]["name"] == "get_incident_priority"
    assert "/100" in m["content"] and "[C1]" in m["content"] and m["citations"][0]["link"] == "/priority"
    assert counts() == before
