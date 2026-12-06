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


# ---------------------------------------------------------------- FIXORA phase 5: deploy / rollback
def test_deploy_actions_only_to_built_in_releases():
    for action in ("deploy_version", "rollback_deployment"):
        ok = {"action": action, "target": "sentinel-demo-app", "params": {"version": "v1"}}
        assert runner.validate(ok) is None
        for bad in ({"version": "v3"}, {"version": "latest; rm -rf /"}, {}, None):
            assert "refused" in runner.validate({**ok, "params": bad})
        assert "refused" in runner.validate({**ok, "target": "postgres"})


def test_allowlists_stay_in_sync():
    """CLAUDE.md: every executable recovery action must be in BOTH the backend and the agent allowlist."""
    from app.ai.schema import EXECUTABLE_ACTIONS
    from app.deployments.service import DEPLOYABLE
    assert set(EXECUTABLE_ACTIONS) <= agent.ALLOWED_ACTIONS
    assert agent.ALLOWED_ACTIONS - set(EXECUTABLE_ACTIONS) == {"inject_failure", "deploy_version"}  # demo controls
    assert agent.ALLOWED_VERSIONS == set(DEPLOYABLE)
