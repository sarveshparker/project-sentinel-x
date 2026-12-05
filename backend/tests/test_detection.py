from tests.conftest import AGENT, open_cpu_incident, push, sample


def test_health_endpoint(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_single_spike_does_not_open_incident(client):
    push(client, sample(), 5)
    push(client, sample(cpu_percent=99.0), 2)  # below the 3-sample confirmation window
    push(client, sample(), 1)
    assert client.get("/api/incidents?status=active").json()["incidents"] == []


def test_sustained_spike_opens_one_incident_with_rule_based_diagnosis(client):
    inc = open_cpu_incident(client)
    assert inc["service"] == "shopfront-api"
    assert any(s["metric"] == "cpu_percent" for s in inc["signals"])
    d = inc["diagnosis"]
    assert d["engine"] == "rule-based" and "GEMINI_API_KEY" in d["fallback_reason"]
    assert d["root_cause_category"] == "cpu_saturation"
    assert d["recommended_action"] == "restart_container"
    # every cited evidence ID exists in the stored evidence
    refs = {e["ref"] for e in inc["evidence"]}
    assert d["evidence"] and all(e["evidence_id"] in refs for e in d["evidence"])
    assert d["evaluation"]["grounding_score"] == 1.0


def test_ongoing_failure_is_correlated_not_duplicated(client):
    open_cpu_incident(client)
    push(client, sample(cpu_percent=99.0, error_rate=0.4), 6)
    active = client.get("/api/incidents?status=active").json()["incidents"]
    assert len(active) == 1
    assert {s["metric"] for s in active[0]["signals"]} >= {"cpu_percent", "error_rate"}
    events = client.get(f"/api/incidents/{active[0]['id']}/timeline").json()["events"]
    assert any(e["kind"] == "correlated" for e in events)


def test_service_down_is_critical(client):
    push(client, sample(), 3)
    push(client, sample(health="down", cpu_percent=None, container_status="exited (1)", error_rate=1.0), 3)
    from tests.conftest import wait_for
    inc = wait_for(lambda: next(iter(client.get("/api/incidents?status=active").json()["incidents"]), None))
    assert inc["severity"] == "critical"


def test_metrics_and_services_endpoints(client):
    push(client, sample(), 2)
    m = client.get("/api/metrics").json()
    assert m["target"]["status"] == "healthy" and m["agent"]["online"] is True
    names = [s["name"] for s in client.get("/api/services").json()["services"]]
    assert "shopfront-api" in names and "sentinel-recovery-agent" in names
    assert client.get("/api/metrics/history").json()["points"]


def test_agent_requires_token(client):
    r = client.post("/api/agent/telemetry", json={"agent_id": "x", "executor": "process", "services": []})
    assert r.status_code == 401
    r = client.post("/api/agent/telemetry", headers={"Authorization": "Bearer wrong"},
                    json={"agent_id": "x", "executor": "process", "services": []})
    assert r.status_code == 401
    assert client.post("/api/agent/jobs/claim?agent_id=x", headers=AGENT).status_code == 200
