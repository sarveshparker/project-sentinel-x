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

---

# Web audit fixes (branch `fix/audit-findings`)

Findings from the full-stack website audit. Same rules as above: no architecture change, no schema migration, design
unchanged. No new dependencies: the rate limiter is a small in-memory class instead of slowapi.

## Security

| Finding | File(s) | Change |
|---|---|---|
| SEC-001 | `frontend/next.config.ts` | `headers()` on every route: `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` (camera/microphone/geolocation off) and a **report-only** CSP whose `connect-src` is `'self'` plus the origin of `NEXT_PUBLIC_API_URL`. Switch to the enforcing header once it reports clean in production |
| SEC-002 | `backend/app/api/routes.py`, `frontend/app/recovery/page.tsx`, `frontend/lib/api.ts`, `agent/main.py`, `.env.example` | `GET /api/audit` uses `require_operator`. The Recovery Center shows the audit log only when signed in, otherwise "Sign in to view the audit log". The agent id comes from `AGENT_ID` (default `demo-agent`) instead of the machine hostname |
| SEC-003 | `backend/app/main.py` | `docs_url`, `redoc_url`, `openapi_url` are `None` when `ENVIRONMENT=production` |
| SEC-004 | `frontend/lib/operator.ts`, `components/OperatorControl.tsx` | The operator key is held in memory only; sessionStorage keeps just the name (pre-fills the form). The old `sentinel.operator` entry is removed on load. A reload signs out |
| SEC-005 | `backend/app/main.py` | Plain ASGI middleware: `nosniff`, `Strict-Transport-Security: max-age=63072000; includeSubDomains`, `X-Frame-Options: DENY`, `Cache-Control: no-store` on `/api/*`. (A `BaseHTTPMiddleware` version changed request scheduling enough to make `test_SX006…` race the supervisor loop, so it was replaced) |
| SEC-006 | `backend/app/api/deps.py`, `routes.py`, `frontend/lib/api.ts` | Per-IP sliding-window limiter: 10/min on `/api/auth/verify`, 10 failed operator keys/min on any operator endpoint. 429 with `Retry-After`. Sign-in shows "Too many sign-in attempts". In-memory, per process |

## API usage and performance

| Finding | File(s) | Change |
|---|---|---|
| API-001 | `frontend/hooks/usePoll.ts` (`useSharedPoll`), `hooks/useMetricHistory.ts`, all polling pages, `backend/app/api/routes.py` | Callers of the same endpoint share one request stream (keyed), at the fastest interval among subscribers; existing intervals kept. Active incidents fetched once (`limit=20`, shared with the sidebar badge) and sliced to 10 on the dashboard. Metrics history fetched once, then only newer points via the new optional `since` parameter (backward compatible). Polling pauses while the tab is hidden and refreshes when it is shown |
| PERF-001 | `frontend/app/page.tsx` | `MetricChart` (recharts) loaded with `next/dynamic`, `ssr: false`, with a 170 px skeleton (same height as the chart) |

## SEO

| Finding | File(s) | Change |
|---|---|---|
| SEO-001 | `frontend/app/layout.tsx`, `app/*/layout.tsx` (new) | Title template `%s · Sentinel X`; each route sets its title and description in a server `layout.tsx` (the pages are Client Components) |
| SEO-002 | `app/robots.ts`, `app/sitemap.ts` (new), `app/layout.tsx` | robots.txt disallows everything (ops console), sitemap lists the 7 routes, root metadata `robots: { index: false, follow: false }` |
| SEO-003 | `app/layout.tsx`, `app/*/layout.tsx` | `metadataBase` = production URL, Open Graph and Twitter basics, `alternates.canonical` per route (none on `/incidents/[id]`) |
| SEO-004 | `app/manifest.ts`, `app/apple-icon.tsx` (new) | Web manifest. Apple icon rendered from the sidebar brand mark (`app/favicon.ico` is still the stock Next.js icon, so it was not reused) |

## UX and accessibility

| Finding | File(s) | Change |
|---|---|---|
| UX-001 | `components/Shell.tsx`, `OperatorControl.tsx`, `ui.tsx` | Below `sm`: brand on one line, connection pills become dots with the label kept for screen readers, sign-in button icon-only with `aria-label`, right-edge fade on the scrolling mobile nav |
| A11Y-001 | `components/MetricChart.tsx` | Chart `figure` has `role="img"` and an `aria-label` such as "CPU utilisation over time, current 6%, threshold 85%, within threshold" |
| A11Y-002 | `components/OperatorControl.tsx`, `ui.tsx` | Focus returns to the header button when the dialog closes (sign-in, or sign-out after a successful sign-in). `Button` accepts `ref` and `ariaLabel` |
| A11Y-003 | `components/Shell.tsx` | "Skip to content" link to `<main id="main">` |
| A11Y-004 | `app/services/page.tsx`, `components/incident.tsx`, `MetricChart.tsx` | Services table has an sr-only caption and `scope="col"`. 10 px text raised to 11 px |

## Checks

- Backend: `pytest -q` 70 passed (65 existing + 5 new in `tests/test_security_hardening.py`); existing tests now send the operator key to `/api/audit`. `python -m compileall app` clean.
- Frontend: `npm run lint`, `npx tsc --noEmit`, `npm run build` clean.
- Browser check on a local production build against a scratch backend: security headers present, per-route titles and canonicals, the dashboard's 5 endpoints each polled once per interval (history with `since`), charts update, audit log hidden until sign-in, only the name in sessionStorage, focus return, skip link, no horizontal overflow at 375 px.

Not in this branch (to be decided separately): DB-001 persistent storage, BE-001 `GEMINI_API_KEY`, DEV-001 moving the agent, DEV-002 Render plan.

---

# Hosting fixes (branch `fix/hosting-findings`)

| Finding | File(s) | Change |
|---|---|---|
| DB-001 | `backend/app/config.py`, `app/database/__init__.py`, `requirements.txt`, `render.yaml`, `.env.example` | Optional PostgreSQL: a `postgres://` / `postgresql://` `DATABASE_URL` is mapped to SQLAlchemy's psycopg 3 driver (`psycopg[binary]` added); empty or unset keeps the SQLite file. `pool_pre_ping` on Postgres. `init_db()` uses `create_all(checkfirst=True)` (idempotent). `DATABASE_URL` added to `render.yaml` with `sync: false`. No data migration (production SQLite is wiped on every restart anyway) |
| DB-001 | `app/incidents/service.py`, `ai/investigator.py` | Values written to length-limited columns are clipped (`audit`, `timeline`, evidence label). PostgreSQL rejects over-long strings where SQLite did not, and the audit `target` is a request path chosen by unauthenticated clients |
| DB-001 | `backend/tests/test_database_backends.py`, `tests/conftest.py` | URL normalisation, empty-URL fallback, the schema compiled for the PostgreSQL dialect, and a live round trip that runs only with `TEST_DATABASE_URL`. With that variable set, the whole suite runs against Postgres |
| DEV-001 | `Dockerfile.agent`, `Dockerfile.agent.dockerignore`, `scripts/agent-entrypoint.sh`, `docs/DEPLOYMENT.md`, `README.md` | One container runs the agent in process mode with the demo app as its child (`127.0.0.1:8001`). Configured by `SENTINEL_API_URL`, `AGENT_TOKEN`, `AGENT_ID` (`CHAOS_TOKEN` generated per start if unset). Non-root, no open port, only the code is copied in. No paid service added to `render.yaml` |
| test | `backend/tests/test_audit_regressions.py` | `test_SX006…` accepts ≥ 2 diagnoses: the app's own 2 s supervisor loop can also re-investigate the timed-out job, which made the test fail now and then |

Not tested here: a real PostgreSQL server and `docker build` (neither is installed on this machine). The Postgres
round-trip test is skipped without `TEST_DATABASE_URL`.

---

# Live-site penetration test fixes (Dec 5, 2026)

Found by testing the public Vercel site and Render backend from outside, then confirmed in code.

| Finding | Severity | File(s) | Change |
|---|---|---|---|
| SEC-007 | Medium | `backend/app/main.py`, `app/config.py` | FastAPI reads and JSON-parses a body **before** the auth dependency runs, and nothing capped its size (a 3 MB body with a fake token was parsed before the 401). New ASGI `BodySizeLimitMiddleware` rejects bodies over `MAX_BODY_BYTES` (default 1 MiB, above the telemetry schema's worst case) with 413, from `Content-Length` and by counting streamed/chunked bytes, before the app sees them |
| SEC-008 | Medium | `backend/app/api/deps.py`, `app/monitoring/ingest.py` | Bad agent tokens were never rate-limited and each one wrote an audit row that was never pruned (unauthenticated, unbounded DB writes under the global write lock). Failed agent-token checks now share the operator's limiter design (10/min/IP, then 429 with no audit row). Auth-denial audit rows are kept 24 h and capped at the newest 2,000; all other audit rows are kept |
| SEC-008 | Low–Medium | `backend/app/api/deps.py`, `app/api/routes.py` | Lockout DoS: after 10 wrong keys from an IP, the **correct** operator key from that IP also got 429 (shared venue Wi-Fi/NAT ⇒ anyone could lock the presenter out). Correct secrets are now always accepted; only failures are counted and throttled. The separate sign-in limiter that also counted successful checks was removed (failures on `/api/auth/verify` are covered by the failure limiter). Safe because both secrets are long random values |
| SEC-009 | Low | `frontend/next.config.ts` | ~~The CSP was `Report-Only` with no report endpoint, so it protected nothing; it was switched to enforced.~~ **Reverted at the owner's request:** the CSP is back to `Content-Security-Policy-Report-Only` (open finding, not fixed) |

Verified not vulnerable: forged `CF-Connecting-IP` (Cloudflare returns 403, so the limiter cannot be bypassed), CORS
from foreign origins, unauthenticated writes, docs/OpenAPI in production, secrets or source maps in the JS bundles,
exposed `.env`/`.git`.

Tests: 7 new/updated in `tests/test_security_hardening.py`; backend 84 passed, 1 skipped. Over 26 full runs,
`test_SX020…` failed once (it races the background investigation thread; not reproduced in the other 25 runs,
and 14/14 clean before these changes). Frontend lint and types clean.
