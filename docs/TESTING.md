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
| `test_audit_regressions.py` | one test per audit bug (SX-001…SX-021, see `BUG_TRACKER.md`): resolved incidents can't be re-opened · approvals die with their diagnosis · non-JSON Gemini reply falls back · ungrounded output can't propose an executable action · rule engine doesn't invent causes · prompt injection marked, flagged and contained · never-run jobs don't block a retry · denied approvals audited · degraded→down raises severity · failed actions dropped from alternatives · output bounds · invalid ids · duplicate approval · 6 concurrent `/recover` → one job |
| `test_security_hardening.py` | audit log needs the operator key · security headers and `no-store` on `/api` · rate limits on sign-in and failed keys (429 + `Retry-After`) · `since` on metrics history |
| `test_rca_evaluation.py` | known-root-cause evaluation through the full pipeline: CPU, memory, upstream 5xx, crash, bad config, hung process, and three "insufficient evidence" cases that must stay `unknown` · audit IP masking |
| `test_agent_allowlist.py` | the agent's local allowlist: refuses other containers, unknown actions and unknown scenarios, and reports refusals as failed |

Last run (Dec 5, 2026, macOS, Python 3.14.5): **65 passed** (see `TEST_REPORT.md`).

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
| cpu_hog | 8 s | cpu_saturation → restart (0.75) | recovered in 13.7 s; CPU 100% → 3%, p95 318 ms → 10 ms |
| memory_leak | 30 s | memory_exhaustion → restart (0.75) | recovered in 14.0 s |
| error_storm | 10 s | dependency_failure → restart (0.6) | recovered in 20 s; errors 27.1% → 0% |
| crash | 6 s | service_crash → restart (0.85) | recovered in 20 s; errors 100% → 0% |
| bad_config + forced restart | 8 s | configuration_fault → rollback (operator chose restart) | restart **verification failed** (errors 28.8%), re-investigated → rollback_config → recovered (114 s total) |
| bad_config | 8 s | configuration_fault → rollback (0.7) | recovered in 20 s |

Recorded 5 Dec 2026 on the audit branch (see `TEST_REPORT.md`).

## Manual security checks (pre-demo checklist)

```bash
curl -s -X POST localhost:8000/api/incidents/1/recover                             # → 401
curl -s -X POST localhost:8000/api/incidents/1/recover -H "X-Operator-Key: wrong"  # → 401
curl -s -X POST localhost:8000/api/agent/telemetry -d '{}'                         # → 401
git check-ignore .env && echo ".env is not tracked"
git grep -n -i "AIza\|token_urlsafe(" -- ':!docs' ':!README.md' ':!scripts/init_env.py' ':!scripts/agent-entrypoint.sh' || true   # no committed keys
```
