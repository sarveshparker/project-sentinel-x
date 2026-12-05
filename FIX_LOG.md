# Sentinel X: Fix Log

Branch `audit/sentinel-x-repairs`. Each entry: what changed, why, and how it was checked. Bug details are in
[BUG_TRACKER.md](BUG_TRACKER.md). Process for every backend fix: failing test first → smallest change → full suite.

No architecture changes, no new dependencies, no schema migrations (no column added or dropped, so existing
`sentinel.db` files keep working). Design and visual identity unchanged.

## Backend: incident lifecycle and recovery safety

| Bug | File(s) | Change |
|---|---|---|
| SX-001 | `api/routes.py` | `/investigate` returns 409 for `recovered` / `auto_resolved` incidents |
| SX-002 | `recovery/service.py`, `ai/investigator.py` | New `supersede_approvals()`, called whenever a new diagnosis is stored (audit `approval_superseded` plus a timeline event). `request_recovery` also rejects (403, audited) an approval whose `diagnosis_id` is not the latest diagnosis |
| SX-008 | `api/routes.py`, `recovery/service.py` | `_keep_denials()` commits audit rows for 400/403/409 on approve, reject and recover (it replaces the old recover-only special case). Denied rejects are now audited |
| SX-009 | `incidents/service.py`, `anomaly/detector.py` | Health signals are de-duplicated by (metric, value), so degraded → down correlates. Severity uses the worst health signal |
| SX-016 | `api/deps.py`, `api/routes.py`, `config.py` | Audit IP = the edge proxy's client-IP header (`CLIENT_IP_HEADER`, default `cf-connecting-ip` on Render), else the right-most `X-Forwarded-For` entry. `/api/audit` masks it (`ip:a.b.c.x`). Second fix after production showed Render's internal hop as the right-most entry |
| SX-018 | `ai/evidence.py`, `monitoring/store.py`, `api/routes.py` | Evidence window = max(detection − 45 s, end of the previous incident on the service). Log lines carry a server-side `received` time and are filtered by it. `/api/logs` still returns only `{ts, line}` |
| SX-021 | `recovery/service.py` | Verification check labels state the criterion actually applied (`uptime <= since + 1 s`, `<= threshold`); criteria unchanged |
| SX-020 | `monitoring/ingest.py` | When a new signal is correlated into an incident in `awaiting_approval`, it is re-investigated (trigger "new correlated signal"). The resulting new diagnosis supersedes any approval (SX-002) |

## Backend: AI layer

| Bug | File(s) | Change |
|---|---|---|
| SX-003 | `ai/gemini.py`, `ai/investigator.py` | Response-body parsing moved inside the guarded block (ValueError/TypeError, non-object JSON rejected). The investigator turns any unexpected AI-client exception into a labelled rule-based fallback, so an incident is never left without a diagnosis |
| SX-004 | `ai/guardrails.py` | Zero valid citations removes executable actions from both the recommendation and the alternatives |
| SX-005 | `ai/gemini.py`, `ai/guardrails.py` | System-prompt rule 0 (evidence is untrusted data). Evidence goes in an `<evidence>` block whose tags cannot be forged by evidence text. A regex flags instruction-like evidence (`injection_suspects`), caps AI confidence at 0.5 and forces `needs_review` |
| SX-006 | `ai/evidence.py`, `ai/guardrails.py`, `ai/fallback.py` | Attempts carry `executed`. Only executed-and-failed actions are blocked. The evidence text names never-run jobs explicitly |
| SX-007 | `ai/fallback.py` | Specific causes only with log corroboration (`has(...)`), otherwise a neutral cause, lower confidence and an `uncertainty_notes` entry. An uncorroborated error spike → `unknown` / `manual_investigation` (restart kept as an alternative). Hung vs exited process distinguished |
| SX-010 | `ai/guardrails.py` | Failed actions are also removed from `alternative_actions` |
| SX-011 | `ai/schema.py` | `model_validator`s truncate over-long text and lists (limits in `MAX_TEXT`, `MAX_ITEMS`) |

## Demo application

| Bug | File | Change |
|---|---|---|
| SX-019 | `demo-app/main.py` | The memory-leak fault allocates `os.urandom(8 MiB)` instead of a repeated 1 KiB pattern (macOS compresses repeated pages). 25 ms per allocation |
| SX-019 | `agent/main.py` | Process executor: memory = macOS physical footprint via `proc_pid_rusage` (ctypes; RSS elsewhere). RSS showed 50 MB for a process holding 496 MB because pages were swapped/compressed. Telemetry source reads `psutil + phys_footprint` |
| SX-019 | `backend/app/ai/fallback.py`, `ai/evidence.py` | The memory rule also fires on the app's own health report of memory pressure (cites the health item, confidence ≤ 0.55, with a note that measured memory has not crossed the threshold) |

## Frontend

| Bug | File(s) | Change |
|---|---|---|
| SX-012 | `components/incident.tsx` | Evaluation panel explains what confidence is (and is not) |
| SX-005 (UI) | `components/incident.tsx`, `lib/types.ts` | Evidence items flagged by the injection check get a "suspicious text" tag |
| SX-013 | `lib/api.ts`, `components/OperatorControl.tsx` | Readable validation errors. Sign-in distinguishes rejected / disabled (503) / unreachable / error. Client-side trimmed-name check |
| SX-014 | `lib/api.ts` | A 401 on an operator call clears the stored session |
| SX-015 | `components/OperatorControl.tsx` | Escape closes the dialog. Name field auto-focused, `maxLength=80` (matches the API) |

## Tests and docs

- `backend/tests/test_audit_regressions.py` (new, 22 tests): one or more per bug plus negative-path checks.
- `backend/tests/test_rca_evaluation.py` (new, 14 tests): known-root-cause evaluation and audit-IP masking.
- `ARCHITECTURE.md`, `docs/API.md`, `docs/TESTING.md` updated to describe the new guardrails and API behaviour.
- New: `AUDIT_REPORT.md`, `BUG_TRACKER.md`, `FIX_LOG.md`, `TEST_REPORT.md`.

## Behaviour changes worth knowing before a demo

- An error spike **without** an upstream/timeout log line is now diagnosed `unknown` → `manual_investigation`.
  The demo's `error_storm` writes such log lines, so it still gets `dependency_failure` → restart.
- After a failed restart, `restart_container` is no longer offered at all for that incident (not even as an alternative).
- If a new signal arrives while an incident waits for approval, the diagnosis is re-run and an approval given just
  before is invalidated. The UI shows "Earlier approval invalidated … approve again" in the timeline.
- Re-investigating a closed incident now returns 409. A recurrence opens a new incident.
