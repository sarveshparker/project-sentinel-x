"""The local agent's own allowlist — the last line of defence, independent of the backend."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("sentinel_agent", Path(__file__).resolve().parents[2] / "agent" / "main.py")
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

runner = agent.JobRunner(executor=None, probes=None)


def test_allows_known_action_on_fixed_container():
    assert runner.validate({"action": "restart_container", "target": "sentinel-demo-app", "params": {}}) is None


def test_refuses_other_containers():
    assert "refused" in runner.validate({"action": "restart_container", "target": "postgres", "params": {}})


def test_refuses_unknown_actions():
    assert "refused" in runner.validate({"action": "exec", "target": "sentinel-demo-app", "params": {"cmd": "sh"}})


def test_refuses_unknown_scenarios():
    assert runner.validate({"action": "inject_failure", "target": "sentinel-demo-app",
                            "params": {"scenario": "delete_disk"}})


def test_refused_job_is_reported_as_failed():
    reports = []
    runner.run({"id": 7, "action": "exec", "target": "sentinel-demo-app"}, lambda *a: reports.append(a))
    assert reports and reports[0][1] == "failed"
