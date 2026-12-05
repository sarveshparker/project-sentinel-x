"""AI engine: guardrails, model-chain fallback, rule engine."""
import json

import httpx

from app.ai import gemini
from app.ai.evidence import EvidenceBundle
from app.ai.fallback import diagnose
from app.ai.guardrails import evaluate
from app.ai.schema import CitedEvidence, Diagnosis
from app.config import settings


def bundle(**features):
    b = EvidenceBundle(incident={"id": "INC-0001", "service": "shopfront-api"})
    b.add("metric", "CPU", "CPU utilisation: current 99%", metric="cpu_percent")
    b.add("signal", "sig", "CPU 99% exceeds 85%", metric="cpu_percent")
    b.features.update({"signal_metrics": ["cpu_percent"], "peak": {"cpu_percent": 99}, "attempts": [],
                       "log_text": "", "health": "healthy", "container_status": "running", **features})
    return b


def diag(**over):
    d = dict(summary="s", probable_root_cause="runaway job", root_cause_category="cpu_saturation",
             evidence=[CitedEvidence(evidence_id="E1", observation="cpu high")], affected_services=["shopfront-api"],
             severity="high", confidence=0.9, recommended_action="restart_container", action_rationale="r",
             risk_level="medium", verification_criteria=["cpu < 85%"], alternative_actions=["monitor_only"],
             uncertainty_notes="")
    d.update(over)
    return Diagnosis(**d)


def test_invented_evidence_is_removed_and_confidence_lowered():
    b = bundle()
    d = diag(evidence=[CitedEvidence(evidence_id="E1", observation="ok"),
                       CitedEvidence(evidence_id="E99", observation="hallucinated")])
    fixed, ev = evaluate(d, b, diagnose(b), "gemini:test")
    assert [e.evidence_id for e in fixed.evidence] == ["E1"]
    assert ev["invalid_citations"] == ["E99"] and ev["adjusted_confidence"] < 0.9
    assert ev["verdict"] == "needs_review"


def test_ungrounded_diagnosis_is_capped():
    b = bundle()
    _, ev = evaluate(diag(evidence=[]), b, diagnose(b), "gemini:test")
    assert ev["adjusted_confidence"] <= 0.3


def test_failed_action_is_not_recommended_again():
    b = bundle(attempts=[{"action": "restart_container", "verification": "failed", "status": "succeeded"}])
    fixed, ev = evaluate(diag(alternative_actions=["rollback_config"]), b, None, "gemini:test")
    assert fixed.recommended_action == "rollback_config"


def test_disagreement_with_rule_engine_is_flagged():
    b = bundle()
    _, ev = evaluate(diag(root_cause_category="memory_exhaustion"), b, diagnose(b), "gemini:test")
    assert ev["rule_agreement"] is False and ev["flags"]


def test_rule_engine_escalates_config_fault_after_failed_restart():
    b = bundle(signal_metrics=["error_rate"], peak={"error_rate": 0.4},
               log_text="error config: invalid payments_provider_url",
               attempts=[{"action": "restart_container", "verification": "failed", "status": "succeeded"}])
    d = diagnose(b)
    assert d.root_cause_category == "configuration_fault" and d.recommended_action == "rollback_config"


def test_rule_engine_reports_uncertainty():
    b = bundle(signal_metrics=[], peak={})
    d = diagnose(b)
    assert d.recommended_action == "manual_investigation" and d.confidence <= 0.3


def _ok_response():
    payload = diag().model_dump()
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]})


def test_model_chain_falls_through_to_next_model(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append(url)
        if "model-a" in url:
            return httpx.Response(404, text="model not found")
        return _ok_response()

    monkeypatch.setattr(settings, "gemini_api_key", "k")
    monkeypatch.setattr(settings, "gemini_models", ["model-a", "model-b"])
    monkeypatch.setattr(gemini.httpx, "post", fake_post)
    r = gemini.investigate(bundle(), {"cpu_percent": 85, "memory_percent": 75, "latency_p95_ms": 800, "error_rate": 0.1})
    assert r.model == "model-b" and [a["ok"] for a in r.attempts] == [False, True]


def test_invalid_key_stops_the_chain(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append(url)
        return httpx.Response(400, text='{"error": {"status": "INVALID_ARGUMENT", "details": "API_KEY_INVALID"}}')

    monkeypatch.setattr(settings, "gemini_api_key", "k")
    monkeypatch.setattr(settings, "gemini_models", ["model-a", "model-b"])
    monkeypatch.setattr(gemini.httpx, "post", fake_post)
    try:
        gemini.investigate(bundle(), {"cpu_percent": 85, "memory_percent": 75, "latency_p95_ms": 800, "error_rate": 0.1})
        raise AssertionError("should have raised")
    except gemini.GeminiUnavailable:
        pass
    assert len(calls) == 1


def test_schema_violating_output_falls_to_next_model(monkeypatch):
    def fake_post(url, **kw):
        if "model-a" in url:
            bad = {"candidates": [{"content": {"parts": [{"text": json.dumps({"summary": "only this"})}]}}]}
            return httpx.Response(200, json=bad)
        return _ok_response()

    monkeypatch.setattr(settings, "gemini_api_key", "k")
    monkeypatch.setattr(settings, "gemini_models", ["model-a", "model-b"])
    monkeypatch.setattr(gemini.httpx, "post", fake_post)
    r = gemini.investigate(bundle(), {"cpu_percent": 85, "memory_percent": 75, "latency_p95_ms": 800, "error_rate": 0.1})
    assert r.model == "model-b"
