"""Orchestrates an AI investigation: evidence → Gemini (or rules) → guardrails → persisted diagnosis."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.ai import fallback, gemini
from app.ai.evidence import build_bundle
from app.ai.guardrails import evaluate
from app.ai.schema import EXECUTABLE_ACTIONS
from app.database import unit_of_work
from app.database.models import Diagnosis, Evidence, Incident
from app.incidents.service import get_thresholds, timeline
from app.recovery.service import supersede_approvals

log = logging.getLogger("sentinel.ai")

ai_status: dict[str, Any] = {"last_engine": None, "last_ok_at": None, "last_error": None, "calls": 0, "fallbacks": 0}
_running: set[int] = set()
_running_lock = threading.Lock()


def start_investigation(incident_id: int, trigger: str, background: bool = True) -> bool:
    """Returns False if an investigation for this incident is already running."""
    with _running_lock:
        if incident_id in _running:
            return False
        _running.add(incident_id)
    if background:
        threading.Thread(target=_run, args=(incident_id, trigger), daemon=True, name=f"investigate-{incident_id}").start()
    else:
        _run(incident_id, trigger)
    return True


def _run(incident_id: int, trigger: str) -> None:
    try:
        investigate(incident_id, trigger)
    except Exception:
        log.exception("investigation of incident %s crashed", incident_id)
        with unit_of_work() as db:
            inc = db.get(Incident, incident_id)
            if inc and inc.status == "investigating":
                inc.status = "open"
            timeline(db, incident_id, "investigation_failed", "system", "Investigation crashed; see backend logs")
    finally:
        with _running_lock:
            _running.discard(incident_id)


def investigate(incident_id: int, trigger: str) -> None:
    # 1. snapshot evidence (short, locked)
    with unit_of_work() as db:
        inc = db.get(Incident, incident_id)
        if inc is None:
            return
        prev_status = inc.status
        inc.status = "investigating"
        inc.investigation_runs += 1
        run = inc.investigation_runs
        bundle = build_bundle(db, inc)
        for item in bundle.items:
            db.add(Evidence(incident_id=inc.id, run=run, ref=item["ref"], kind=item["kind"], label=item["label"][:200],
                            content=item["content"], data=item["data"]))
        thresholds = get_thresholds(db)
        timeline(db, inc.id, "investigation_started", "ai",
                 f"Investigation #{run} started ({trigger}); collected {len(bundle.items)} evidence items",
                 evidence=len(bundle.items), previous_status=prev_status)

    # 2. reason (slow, unlocked)
    rule = fallback.diagnose(bundle)
    engine, fallback_reason, latency = "rule-based", None, 0.0
    diagnosis = rule
    ai_status["calls"] += 1
    t0 = time.perf_counter()
    try:
        result = gemini.investigate(bundle, thresholds)
        diagnosis, latency = result.diagnosis, result.latency_ms
        engine = f"gemini:{result.model}"
        ai_status["last_attempts"] = result.attempts
        ai_status.update(last_engine=engine, last_ok_at=time.time(), last_error=None)
    except gemini.GeminiUnavailable as exc:
        fallback_reason = str(exc)[:400]
        latency = (time.perf_counter() - t0) * 1000
        ai_status.update(last_engine="rule-based", last_error=fallback_reason)
        ai_status["fallbacks"] += 1
        log.warning("Gemini unavailable, using rule-based diagnosis: %s", fallback_reason)
    except Exception as exc:  # never let an AI-client bug leave the incident without a diagnosis
        fallback_reason = f"unexpected AI client error ({type(exc).__name__})"
        latency = (time.perf_counter() - t0) * 1000
        ai_status.update(last_engine="rule-based", last_error=fallback_reason)
        ai_status["fallbacks"] += 1
        log.exception("AI client failed unexpectedly; using rule-based diagnosis")

    checked, evaluation = evaluate(diagnosis, bundle, rule, engine)

    # 3. persist + advance the state machine (short, locked)
    with unit_of_work() as db:
        inc = db.get(Incident, incident_id)
        d = Diagnosis(incident_id=incident_id, run=run, engine=engine, fallback_reason=fallback_reason,
                      latency_ms=latency, payload=checked.model_dump(), evaluation=evaluation)
        db.add(d)
        if supersede_approvals(db, inc, f"superseded by investigation #{run}"):
            timeline(db, incident_id, "approval_superseded", "system",
                     f"Earlier approval invalidated: investigation #{run} produced a new diagnosis; approve again")
        inc.root_cause = checked.probable_root_cause
        inc.root_cause_category = checked.root_cause_category
        if inc.status == "investigating":
            inc.status = "awaiting_approval"
        label = "AI" if engine != "rule-based" else "Rule-based fallback"
        timeline(
            db, incident_id, "diagnosis", "ai",
            f"{label} diagnosis: {checked.probable_root_cause} → recommends {checked.recommended_action} "
            f"(confidence {evaluation['adjusted_confidence']:.0%}, {evaluation['verdict']})",
            engine=engine, fallback_reason=fallback_reason, action=checked.recommended_action,
        )
        if checked.recommended_action in EXECUTABLE_ACTIONS:
            timeline(db, incident_id, "approval_requested", "system",
                     f"Human approval required to execute {checked.recommended_action}")
