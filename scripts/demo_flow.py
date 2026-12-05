"""End-to-end smoke test of the self-healing loop against a RUNNING stack.

    python scripts/demo_flow.py cpu_hog            # inject → detect → diagnose → approve → recover → verify
    python scripts/demo_flow.py bad_config --first-action restart_container   # demonstrates a FAILED recovery + escalation

Reads OPERATOR_API_KEY / SENTINEL_API_URL from .env. Exits non-zero if the incident does not end 'recovered'.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
API = os.getenv("SENTINEL_API_URL", "http://127.0.0.1:8000").rstrip("/")
H = {"X-Operator-Key": os.getenv("OPERATOR_API_KEY", "")}
c = httpx.Client(base_url=API, headers=H, timeout=20)


def wait(desc, fn, timeout=120, every=2):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    sys.exit(f"TIMEOUT waiting for {desc}")


def incident(iid):
    return c.get(f"/api/incidents/{iid}").json()


def approve_and_recover(iid, action):
    r = c.post(f"/api/incidents/{iid}/approve", json={"action": action, "operator": "demo-script"})
    r.raise_for_status()
    r = c.post(f"/api/incidents/{iid}/recover", json={})
    r.raise_for_status()
    print(f"  approved + queued {action} (operation #{r.json()['operation']['id']})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", choices=["cpu_hog", "memory_leak", "latency_spike", "error_storm", "crash", "bad_config"])
    ap.add_argument("--first-action", help="override the first approved action (to demo a failed recovery)")
    a = ap.parse_args()

    before = {i["id"] for i in c.get("/api/incidents", params={"status": "all"}).json()["incidents"]}
    t0 = time.time()
    c.post("/api/demo/inject-failure", json={"scenario": a.scenario}).raise_for_status()
    print(f"[{a.scenario}] injected")
    inc = wait("incident", lambda: next((i for i in c.get("/api/incidents", params={"status": "active"}).json()["incidents"]
                                          if i["id"] not in before), None))
    print(f"  {inc['code']} detected after {time.time() - t0:.0f}s: {inc['title']} [{inc['severity']}]")
    iid = inc["id"]
    d = wait("diagnosis", lambda: (x := incident(iid))["status"] == "awaiting_approval" and x)
    g = d["diagnosis"]
    print(f"  diagnosis by {g['engine']}: {g['root_cause_category']} → {g['recommended_action']} "
          f"(confidence {g['evaluation']['adjusted_confidence']}, {g['evaluation']['verdict']})")
    print(f"  root cause: {g['probable_root_cause']}")
    action = a.first_action or g["recommended_action"]
    if action not in ("restart_container", "rollback_config"):
        sys.exit(f"  no executable action recommended ({action}); stopping")
    approve_and_recover(iid, action)

    for attempt in range(3):
        final = wait("terminal state", lambda: (x := incident(iid))["status"] in
                     ("recovered", "recovery_failed", "awaiting_approval") and x["recovery_status"] not in
                     ("queued", "executing", "verifying", "approved") and x, timeout=150)
        if final["status"] == "recovered":
            v = final["verifications"][-1]
            print(f"  RECOVERED — verified in {final['recovery_duration_s']}s total; "
                  f"cpu {v['before'].get('cpu_percent')}→{v['after'].get('cpu_percent')}, "
                  f"p95 {v['before'].get('latency_p95_ms')}→{v['after'].get('latency_p95_ms')} ms, "
                  f"errors {v['before'].get('error_rate')}→{v['after'].get('error_rate')}")
            return
        last_ver = final["verifications"][-1] if final["verifications"] else {}
        print(f"  recovery attempt failed: {final['recovery_status']} — {last_ver.get('reason') or ''}")
        d = wait("re-diagnosis", lambda: (x := incident(iid))["status"] == "awaiting_approval"
                 and len(x["diagnoses"]) > attempt + 1 and x)
        g = d["diagnosis"]
        print(f"  re-diagnosis by {g['engine']}: {g['root_cause_category']} → {g['recommended_action']}")
        if g["recommended_action"] not in ("restart_container", "rollback_config"):
            sys.exit("  escalated to manual investigation")
        approve_and_recover(iid, g["recommended_action"])
    sys.exit("  did not recover")


if __name__ == "__main__":
    main()
