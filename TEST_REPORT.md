# Sentinel X: Test Report

Audit of 5 Dec 2026, branch `audit/sentinel-x-repairs` (uncommitted working tree). macOS, Python 3.14.5, Node with
Next.js 16. Every result below was produced by a command run during the audit; nothing is estimated.

## 1. Summary

| Check | Baseline (before changes) | Final |
|---|---|---|
| Backend `pytest` | 29 passed | **65 passed**, 0 failed |
| New audit regression tests | 11 of 18 failed (defects reproduced) | 22 / 22 pass (`test_audit_regressions.py`) |
| Root-cause evaluation (`test_rca_evaluation.py`) | n/a (new) | 14 / 14 pass |
| `py_compile` (backend, agent, demo app) | ok | ok |
| `eslint .` | clean | clean |
| `tsc --noEmit` | clean | clean (exit 0) |
| `npm run build` | success, 11 routes | success, 11 routes (`/incidents/[id]` partial prerender) |
| `npm audit --omit=dev` | 0 vulnerabilities | 0 vulnerabilities |
| Secret scan (tracked files, diff, new docs) | no hits | no hits; `.env` ignored, no tracked env files |
| End-to-end, 6 scenario runs | 2 failures (SX-018, SX-019) and 1 stall (SX-020) | **6 / 6 recovered and verified** |
| Browser checks (local stack) | 5 UI defects (SX-012…015) | all pass |

## 2. Automated tests

```bash
cd backend && ../.venv/bin/python -m pytest -q      # 65 passed, 2 warnings (third-party deprecation warnings)
```

Each audit bug has at least one test that failed before the fix and passes after it (see `BUG_TRACKER.md`). For SX-021
the test was run against the old labels (fails) and the fixed ones (passes) in this session.

### Root-cause evaluation cases (known cause → expected diagnosis)

Every case runs the full pipeline: ingest → detection → evidence → diagnosis → guardrails. It checks the category,
the recommended action, the confidence bounds, that evidence is cited, and that an uncertain diagnosis says why.

| Case | Expected category → action | Confidence bound | Result |
|---|---|---|---|
| cpu_overload | cpu_saturation → restart_container | ≥ 0.6 | pass |
| memory_exhaustion | memory_exhaustion → restart_container | ≥ 0.6 | pass |
| http_error_spike_upstream | dependency_failure → restart_container | ≥ 0.5 | pass |
| service_unavailable_crash | service_crash → restart_container | ≥ 0.8 | pass |
| memory_reported_by_app_health_only | memory_exhaustion → restart_container | ≤ 0.6 | pass |
| bad_config | configuration_fault → rollback_config | ≥ 0.6 | pass |
| latency_only_no_logs | unknown → manual_investigation | ≤ 0.35 | pass |
| failed_health_check_only | unknown → manual_investigation | ≤ 0.35 | pass |
| error_spike_without_logs | unknown → manual_investigation | ≤ 0.45 | pass |
| hung_process | service_crash → restart_container | ≤ 0.65 | pass |
| audit IP from proxy, masked | `ip:203.0.113.x` | n/a | pass |
| audit IP on Render from `CF-Connecting-IP` | `ip:198.51.100.x` | n/a | pass |
| client-sent `CF-Connecting-IP` ignored off Render | not `6.6.6.x` | n/a | pass |
| valid operator key still accepted | 200 | n/a | pass |

### AI-specific negative tests (all pass)

The Gemini path is exercised with a mocked HTTP layer. Tested cases:
- Non-JSON HTTP 200 → labelled fallback.
- Schema-invalid output → next model.
- 404 → next model.
- Invalid key → chain stops.
- Invented citations → removed, confidence lowered.
- Zero valid citations → no executable action anywhere.
- Injected log text → flagged, confidence capped at 0.5, `needs_review`, action set unchanged.
- Model proposing a shell command → rejected by the schema.
- Over-long fields → truncated.
- Failed action → removed from the recommendation and the alternatives.
- AI unavailable → labelled rule-based fallback.

## 3. End-to-end run (final code)

Setup:
- An isolated copy of the repo with its own SQLite DB, on ports 8100 (backend), 8101 (demo app) and 3100 (UI).
- Real backend and real agent (process executor).
- Real fault injection in the demo app.
- No Gemini key, so diagnosis is rule-based and visibly labelled as such.
- Driven by `scripts/demo_flow.py`, which approves through the operator API like a human would.

| Scenario | Detected after | Diagnosis (rule-based) | Outcome |
|---|---|---|---|
| cpu_hog | 8 s | cpu_saturation → restart, 0.75 | recovered, verified in 13.7 s. CPU 100 → 3.2 %, p95 318 → 10 ms |
| memory_leak | 30 s ("Memory pressure") | memory_exhaustion → restart, 0.75 | recovered, verified in 14.0 s |
| error_storm | 10 s | dependency_failure → restart, 0.6 | recovered, verified in 20.0 s. Errors 27.1 % → 0 % |
| crash | 6 s | service_crash → restart, 0.85 | recovered, verified in 20.0 s. Errors 100 % → 0 % |
| bad_config, operator forces restart | 8 s | configuration_fault → rollback, 0.7 | restart **verification failed** (errors 28.8 %). Re-investigated → configuration_fault, 0.8 ("a restart did not clear it") → rollback_config → recovered in 114.2 s total |
| bad_config, recommended action | 8 s | configuration_fault → rollback, 0.7 | recovered, verified in 20.0 s. Errors 17 % → 0 % |

Before the SX-018/019 fixes, the same run diagnosed the memory leak as CPU saturation (evidence leaked from the
previous incident), and then failed to detect it at all (macOS memory compression). Each fix was checked by running
the scenario again.

## 4. Browser checks (local stack, http://localhost:3100)

| Check | Result |
|---|---|
| Every page loads (Command Center, Services, Incidents, Investigation, Recovery, History, Settings, incident detail) | no console errors |
| Operator dialog: name field focused on open; Escape closes | pass |
| Whitespace-only name | "enter your name" message, no request sent |
| Wrong operator key | "The backend rejected this operator key." |
| Key revoked server-side while signed in | "…rejected by the server. Sign in again." and the session is cleared |
| Invalid settings value (422) | readable message: `consecutive_samples: Input should be a valid integer…` |
| Incident page after the bad_config run (INC-0005) | all 8 lifecycle steps done, rule-based label shown, corrected root cause, failed restart attempt cited (E9), before/after table from real samples |
| Confidence explanation | "…not a measured probability and never bypasses human approval or the action allowlist" renders in the evaluation panel |
| Verification check labels | found SX-021 here ("expected uptime < 18s · observed 18s" shown as passed). Fixed; covered by a unit test |

The console errors listed during testing (401, 422, connection refused) all come from the deliberate negative tests
and from restarting the backend.

**Production site** (https://sentinel-x-command-center.vercel.app/): loaded read-only with no console errors.
No operator action, sign-in or fault injection was performed against production.

**After deployment** (backend on Render from `main`, frontend on Vercel):
- The dashboard loads with no console errors, and the backend and agent show online.
- The new sign-in dialog behaviour works: the name field is focused and Escape closes it.
- `/api/logs` returns only `{ts, line}`.
- Audit IPs are masked. The first deploy recorded Render's internal hop (`10.x`); after the SX-016 follow-up, a failed-key
  request with a forged `X-Forwarded-For` was recorded as the caller's real public address (masked).

## 5. Performance

700 incidents in SQLite:
- `GET /api/incidents?limit=500`: 40 ms, 215 KB.
- `?status=resolved&limit=200`: 16 ms.

The N+1 pattern (SX-017) is real but not a problem at this scale, so it is an accepted limitation.

## 6. Not covered (and why)

| Area | Reason |
|---|---|
| Docker executor | No `docker` CLI on this machine. The agent's allowlist, label check and fixed target are unit-tested (`test_agent_allowlist.py`), but container restarts were not run for real |
| Live Gemini calls | No API key in the test environment, and none was requested. The AI path is tested with a mocked HTTP layer only. A real-model hallucination rate was **not** measured |
| Python dependency CVEs | `pip-audit` not installed; not added, to keep dependencies minimal (limitation L5) |
| Production / Render / Vercel | No deployment or infrastructure change was made (needs your approval) |
| Database-connectivity failure | The demo app has no database (limitation L4) |
| Load / soak testing | Out of scope; only the list-endpoint measurement above |
