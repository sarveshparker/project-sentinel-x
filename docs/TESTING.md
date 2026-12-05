# Testing

## Automated backend tests (pytest)

```bash
cd backend && ../.venv/bin/python -m pytest -q
```

Uses an isolated temporary SQLite database and test secrets. No network: Gemini is mocked.

| File | Covers |
|---|---|
| `test_detection.py` | health endpoint · single spike ignored · sustained spike → one incident + grounded rule-based diagnosis · correlation instead of duplicates · service-down = critical · metrics/services endpoints · agent token required |
| `test_recovery.py` | missing/wrong operator key → 401 + audit · recover without approval → 403 · non-allowlisted / non-proposed actions → 400 · full flow: approve → single-use → fixed target → verifying → unhealthy samples don't verify → 5 healthy → recovered with before/after · failed execution → re-investigation with the attempt as evidence · verification timeout → recovery_failed · reject · failure-injection job + scenario validation |
| `test_ai.py` | invented citations removed, confidence lowered · ungrounded output capped · failed action not repeated · rule-engine disagreement flagged · config fault escalates to rollback · uncertainty reported · model chain: 404 → next model · invalid key stops chain · schema-invalid output → next model |
| `test_agent_allowlist.py` | the agent's local allowlist: refuses other containers, unknown actions and unknown scenarios, and reports refusals as failed |

Last run (Dec 5, 2026, macOS, Python 3.14): **29 passed**.

## Frontend checks

```bash
cd frontend
npx eslint .          # lint (React hooks rules included)
npx tsc --noEmit      # types
npm run build         # production build (Cache Components prerender check)
```

## End-to-end (running stack)

With the backend, agent and (optionally) Docker running:

```bash
.venv/bin/python scripts/demo_flow.py cpu_hog
.venv/bin/python scripts/demo_flow.py memory_leak
.venv/bin/python scripts/demo_flow.py error_storm
.venv/bin/python scripts/demo_flow.py crash
.venv/bin/python scripts/demo_flow.py bad_config --first-action restart_container   # failed recovery → rollback
```

Recorded results (process executor, no Gemini key, so rule-based diagnosis):

| Scenario | Detected after | Diagnosis | Outcome |
|---|---|---|---|
| cpu_hog | ~6 s | cpu_saturation → restart | recovered; CPU 100% → 3%, p95 300 ms → 11 ms, new PID |
| memory_leak | 14 s (statistical z-score, before the static threshold) | memory_exhaustion → restart | recovered in 16 s |
| error_storm | 8 s | dependency_failure → restart | recovered; errors 27.6% → 0% |
| crash | 6 s | service_crash → restart | recovered; availability 0 → 100% |
| bad_config + forced restart | 8 s | configuration_fault → rollback (operator chose restart) | restart **verification failed** (errors 28.8%), re-investigated → rollback_config → recovered |

## Manual security checks (pre-demo checklist)

```bash
curl -s -X POST localhost:8000/api/incidents/1/recover                             # → 401
curl -s -X POST localhost:8000/api/incidents/1/recover -H "X-Operator-Key: wrong"  # → 401
curl -s -X POST localhost:8000/api/agent/telemetry -d '{}'                         # → 401
git check-ignore .env && echo ".env is not tracked"
git grep -n -i "AIza\|token_urlsafe(" -- ':!docs' ':!README.md' || true           # no committed keys
```
