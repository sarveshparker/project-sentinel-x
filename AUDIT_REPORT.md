# Sentinel X: Technical Audit Report

**Audit date:** 5 Dec 2026  **Branch:** `audit/sentinel-x-repairs` (from `main` @ `3b2b884`)  **Platform:** macOS, Python 3.14.5, Node / Next.js 16.5.0

Companion documents: [BUG_TRACKER.md](BUG_TRACKER.md) (every issue and its status), [FIX_LOG.md](FIX_LOG.md)
(what changed and why), [TEST_REPORT.md](TEST_REPORT.md) (what was run and the results).

## 1. Scope and method

Every source file was read: backend (`backend/app/**`, 1,900 lines), recovery agent (`agent/main.py`), demo app
(`demo-app/main.py`), frontend (all 7 pages, 11 components, hooks, API client), Docker/Compose, Prometheus,
Render and Vercel config, `.env*` handling, docs and the existing tests. Then:

1. Ran the existing checks to get a baseline (pytest, ESLint, `tsc`, `next build`, `npm audit`).
2. Wrote a **failing regression test for each suspected defect** before changing code (`backend/tests/test_audit_regressions.py`).
3. Fixed each defect with the smallest safe change, re-ran the full suite after each repair.
4. Ran the real stack locally (backend + agent in process mode + frontend) and drove the full
   DETECT → … → RECORD loop for all five failure scenarios, plus the UI in a browser.
5. Opened the live Vercel deployment read-only (no operator actions were taken against production).

Secrets: `.env`, `.env.cloud` and `frontend/.env.local` exist locally. Only their variable **names** were inspected.
None are tracked by git, and a pattern scan of the full git history found no committed keys or tokens.

## 2. Architecture (as found)

```
Next.js 16 (Vercel) ──REST poll──▶ FastAPI control plane (Render, SQLite)
                                      ├─ anomaly/ detector (thresholds + consecutive samples + z-score)
                                      ├─ incidents/ state machine, correlation, timeline, audit
                                      ├─ ai/ evidence bundle → Gemini (constrained JSON) → guardrails; rule engine fallback
                                      └─ recovery/ approval → job queue → verification
Local recovery agent ──outbound HTTPS──▶ control plane   (pushes telemetry, pulls approved jobs)
  └─ Docker SDK or child process → sentinel-demo-app (the only managed target)
```

The design is sound. The safety model (fixed target, two-sided allowlist, single-use expiring approvals, outbound-only
agent, verification-gated `recovered`) was already implemented and tested. Most defects found are in the
**edges of the state machine** and in **how much the AI and the rule engine are trusted**.

## 3. Baseline results (before any change)

| Check | Result |
|---|---|
| `pytest` (backend) | 29 passed |
| `eslint .` | clean |
| `tsc --noEmit` | clean |
| `next build` | success (11 routes, `/incidents/[id]` partially prerendered) |
| `npm audit --omit=dev` | 0 vulnerabilities |
| git history secret scan | no hits |
| New audit regression tests | **11 of 18 failed**, which reproduces the defects below |

## 4. Findings summary

| ID | Sev | Area | Finding |
|---|---|---|---|
| SX-001 | P1 | Lifecycle | `POST /investigate` on a **recovered / auto-resolved** incident reopens it to `awaiting_approval`, so it can be approved and "recovered" a second time, and a second active incident can exist for the same service |
| SX-002 | P1 | Approval | An approval stays valid after a **newer diagnosis** replaces the one it was given for, so `/recover` can execute an action the current diagnosis no longer proposes |
| SX-003 | P1 | AI | A Gemini **HTTP 200 with a non-JSON body** (proxy/HTML error) raises an uncaught `JSONDecodeError`. The investigation crashes, the incident is left `open` with **no diagnosis**, and nothing retries it |
| SX-004 | P2 | AI guardrails | A diagnosis with **zero valid citations** (all evidence hallucinated) can still recommend `restart_container`, and the operator can approve it |
| SX-005 | P2 | AI security | **Prompt injection**: untrusted log lines go into the prompt with no data/instruction boundary, and the system prompt never says evidence is untrusted. Injected text is not detected and confidence is not affected |
| SX-006 | P2 | AI / recovery | The repeat-guard treats a job that **never ran** (dispatch timeout while the agent was offline) as a failed attempt. A crashed service then can never be restarted by Sentinel |
| SX-007 | P2 | AI hallucination | The rule-based engine **states specific causes the evidence does not show** ("unbounded cache growth", "payments upstream timing out", "runaway background workload", "payments provider URL"). It is tuned to the demo scenarios, not grounded |
| SX-008 | P2 | Audit | **Denied approvals are not audited**: the audit row is written in the same transaction that the 400/409 rolls back. The docs claim all denials are recorded |
| SX-009 | P3 | Detection | A health signal going **degraded → down** is not correlated (same metric key), so severity stays `high` instead of `critical` |
| SX-010 | P2 | AI guardrails | The repeat-guard replaces the failed action as the *recommendation* but leaves it in `alternative_actions`, so the operator can still approve the failed action again |
| SX-011 | P3 | AI output | No bounds on AI string lengths or list sizes. An over-long answer is stored and rendered verbatim |
| SX-012 | P3 | AI / UI | Confidence is shown as a percentage with no explanation that it is a model self-assessment adjusted by heuristics, not a measured probability |
| SX-013 | P3 | Frontend | Validation errors (422) are shown as raw JSON. Sign-in reports "the backend rejected this key" when operator auth is not configured (503) or the server errors |
| SX-014 | P3 | Frontend | After the server rejects a stored operator key (401), the UI still shows the operator as signed in |
| SX-015 | P3 | Accessibility | The operator dialog has no Escape-to-close and no initial focus |
| SX-016 | P3 | Security / privacy | Client IPs from failed auth attempts are published **unmasked** on the public `/api/audit`. The logged IP comes from the client-controlled left-most `X-Forwarded-For` value |
| SX-017 | P3 | Performance | The incident list does one extra query per incident (N+1), and the History page polls up to 700 incidents every 5 s. Measured before deciding whether to fix (see tracker) |
| SX-018 | P1 | AI evidence | *Found in the end-to-end run.* The evidence window ignores incident boundaries, so the previous incident's CPU peak and log lines were cited as evidence for a memory leak, which was diagnosed (and marked *trusted*) as CPU saturation |
| SX-019 | P2 | Fault injection | *Found in the end-to-end run.* On macOS the injected memory leak is compressed away, so the monitored memory never crosses its threshold while the app itself reports 86 % |
| SX-020 | P2 | Correlation | *Found in the end-to-end run.* A new signal correlated into an incident awaiting approval does not refresh its diagnosis |
| SX-021 | P3 | UI / verification | *Found in the final browser check.* Verification check labels (`uptime < 18s`, `< threshold`) were stricter than the criterion actually applied, so a passed check could look like a failure |

Severity key: **P0** critical security/data integrity · **P1** major functionality failure · **P2** important bug ·
**P3** minor. No P0 was found: every unsafe path still needed a valid operator key and a human approval, and the
agent's local allowlist and fixed target held in every test.

## 5. Areas audited with no defect found

- **Command execution**: no shell, `exec` or user-supplied container name anywhere in backend or agent. The agent
  re-validates action, target and scenario, and requires the `sentinel.managed=true` label.
- **Auth**: constant-time comparison, fail-closed when keys are unset (503), every state-changing route protected.
- **SQL injection**: all DB access goes through SQLAlchemy expressions. No raw SQL with interpolation.
- **XSS**: React escapes all text. No `dangerouslySetInnerHTML`. Logs are rendered in `<pre>` as text.
- **CORS**: explicit origin list and methods. No wildcard with credentials.
- **Verification**: `recovered` is only set by `verification_step` after N consecutive healthy samples plus a fresh-process check.
- **Concurrency**: the global write lock and in-flight check let exactly one of 6 parallel `/recover` calls queue a job (new test).
- **Frontend**: no console errors, hydration errors, or TypeScript/ESLint findings. Empty and loading states exist on every page. Every visible button calls a real endpoint.

## 6. Accepted limitations (documented, not changed)

See the "Accepted limitations" section of [BUG_TRACKER.md](BUG_TRACKER.md): no rate limiting on operator-key guesses,
public read API by design, agent-side job thread not killable, no DB-backed failure scenario, Python deps not
CVE-scanned (pip-audit is not installed and was not added), numeric claims in AI observations not cross-checked,
single-instance SQLite and in-memory detector state.

## 7. Outcome

21 findings: **20 fixed and verified**, 1 accepted limitation (SX-017, measured), 0 unresolved, 0 P0.

- Backend tests: 29 → **63 passed**. ESLint, `tsc` and `next build` are clean. `npm audit`: 0 vulnerabilities. Secret scan clean.
- End-to-end, real agent and real fault injection: **6 / 6 scenario runs recovered and verified**, including
  failed restart → re-diagnosis → rollback.
- Not covered: the Docker executor (no Docker here) and live Gemini (mocked only). Nothing was deployed.

See [TEST_REPORT.md](TEST_REPORT.md) for final numbers and [BUG_TRACKER.md](BUG_TRACKER.md) for per-issue status.
