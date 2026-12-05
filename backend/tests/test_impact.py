"""Phase 3 — Impact: dependency map integrity, blast radius, origin vs symptom, and the live endpoints."""
from app.impact.analysis import analyse, blast_radius, downstream, upstream
from app.impact.topology import EDGES, NODE_BY_ID, NODES
from tests.conftest import push, sample

ALL_HEALTHY = {n.id: "healthy" for n in NODES}


def test_topology_has_no_dangling_or_decorative_edges():
    ids = {n.id for n in NODES}
    assert len(ids) == len(NODES), "duplicate node id"
    for e in EDGES:
        assert e.source in ids and e.target in ids, e
        assert e.kind in ("depends_on", "monitors")
        assert e.strength in (("hard", "soft") if e.kind == "depends_on" else ("none",))
        assert e.evidence.strip(), f"edge {e.source}->{e.target} must cite the code that creates it"
    for n in NODES:
        assert n.parent is None or n.parent in ids


def test_payments_outage_matches_the_brief_example():
    """Payment API unavailable → checkout and the storefront affected, catalog still works, payments is the origin."""
    health = {**ALL_HEALTHY, "payments-provider": "down", "checkout": "degraded", "shopfront-api": "degraded"}
    br = blast_radius("payments-provider", health)
    affected = {r["id"] for r in br["affected"]}
    assert affected == {"checkout", "shopfront-api"}
    assert br["customer_facing"] is True
    assert "catalog" in br["unaffected_healthy"]
    result = analyse(health)
    assert [o["id"] for o in result["origins"]] == ["payments-provider"]
    assert {s["id"] for s in result["symptoms"]} == {"checkout", "shopfront-api"}
    assert "Investigate Payments provider first" in result["origins"][0]["recommendation"]


def test_soft_dependencies_are_at_risk_not_affected():
    br = blast_radius("session-cache", ALL_HEALTHY)
    assert {r["id"] for r in br["at_risk"]} == {"shopfront-api"}
    assert br["affected"] == []


def test_monitoring_edges_do_not_spread_failure():
    # Prometheus going down costs visibility only.
    assert downstream("prometheus") == []
    assert all(r["id"] != "prometheus" for r in upstream("shopfront-api"))


def test_cycles_terminate():
    # control plane ↔ agent depend on each other; traversal must still finish and not list the start node.
    assert all(r["id"] != "sentinel-control-plane" for r in downstream("sentinel-control-plane"))
    assert {r["id"] for r in upstream("sentinel-recovery-agent")} >= {"sentinel-control-plane", "sentinel-database"}


def test_all_healthy_has_no_origins():
    r = analyse(ALL_HEALTHY)
    assert r["origins"] == [] and r["symptoms"] == []
    assert r["summary"].startswith("All observed components are healthy")


def test_impact_endpoint_reports_unknown_without_telemetry(client):
    body = client.get("/api/impact").json()
    status = {n["id"]: n["status"] for n in body["nodes"]}
    assert status["shopfront-api"] == "unknown"
    assert status["payments-provider"] == "unknown"  # never guessed
    assert status["sentinel-database"] == "healthy"  # a real SELECT 1
    assert status["sentinel-recovery-agent"] == "unknown"
    assert len(body["edges"]) == len(EDGES)


def test_impact_endpoint_uses_reported_component_health(client):
    comps = [{"name": "payments-provider", "status": "down", "detail": "40 payment calls, 100% failed"},
             {"name": "checkout", "status": "degraded", "detail": "p95 900 ms, 60% errors"},
             {"name": "catalog", "status": "healthy", "detail": "ok"}]
    push(client, sample(health="degraded", health_detail=["60% of recent requests failed"], components=comps))
    body = client.get("/api/impact").json()
    status = {n["id"]: n["status"] for n in body["nodes"]}
    assert status["payments-provider"] == "down" and status["catalog"] == "healthy"
    assert status["orders-db"] == "unknown"  # not reported → unknown, not healthy
    assert status["sentinel-recovery-agent"] == "healthy"
    assert body["analysis"]["origins"][0]["id"] == "payments-provider"


def test_component_names_are_validated(client):
    bad = sample(components=[{"name": "../etc", "status": "down"}])
    r = client.post("/api/agent/telemetry", headers={"Authorization": "Bearer test-agent-token"},
                    json={"agent_id": "a", "executor": "process", "services": [bad]})
    assert r.status_code == 422


def test_components_are_not_stored_in_metric_history(client):
    push(client, sample(components=[{"name": "catalog", "status": "healthy"}]))
    from app.database import unit_of_work
    from app.database.models import MetricSample
    with unit_of_work() as db:
        row = db.query(MetricSample).first()
        assert "components" not in row.data


def test_node_detail_and_unknown_node(client):
    d = client.get("/api/impact/checkout").json()
    assert {u["id"] for u in d["upstream"]} == {"payments-provider", "orders-db", "worker-pool"}
    assert {r["id"] for r in d["downstream"]} == {"shopfront-api"}
    assert d["node"]["business"] == NODE_BY_ID["checkout"].business
    assert client.get("/api/impact/nope").status_code == 404
