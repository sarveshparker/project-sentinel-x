# FIXORA upgrade: Phase 1 audit and Phase 2 plan

Audit of the existing application in `project-sentinel-x`, written before any feature code was changed.
Branch: `upgrade/fixora`.
No secret values appear in this document; environment variables are listed by name only.

## 0. Safety state before the upgrade

| Item | State |
|---|---|
| Production (live) | Frontend https://sentinel-x-command-center.vercel.app runs commit `22ec656` (monochrome + 3D X). Backend https://sentinel-x-backend-mw7y.onrender.com runs `08e61ed`. Both healthy; agent online. |
| `main` | `22ec656`, identical to `origin/main`. |
| Uncommitted work | 48 files from the "SentinelArena" redesign session: parchment/emerald theme, new `/monitoring` and `/lab` pages, `/services` page and the 3D wordmark removed, `latency_spike` scenario + `latency_degradation` RCA category in the backend, agent and demo app. **Not committed and not deployed.** It came along onto `upgrade/fixora` untouched. |
| Recovery points | Tag `checkpoint/pre-fixora-main` → `22ec656` (what production runs). Tag `checkpoint/pre-fixora-upgrade` → a snapshot commit of `22ec656` + every uncommitted file (git-ignored secrets and the SQLite file excluded). Restore either with `git checkout <tag>`. Both tags are local only. |
| Other sessions | "Fixora self-healing operations platform" is building a **separate** app in `HACKTHON/fixora` and has confirmed it does not touch this folder. "SentinelArena …" is idle. |

## Decisions taken after the audit (2026-12-06)

| Question | Decision |
|---|---|
| Brand | **Keep "Sentinel X".** The SentinelArena name from the redesign session was reverted; "FIXORA" stays the name of this upgrade project only. |
| Redesign | **Build on it.** The parchment/emerald redesign was committed on `upgrade/fixora` and the new modules use its components. |
| Copilot AI provider | **Claude (Anthropic API).** A new, separate client used only by Copilot; RCA keeps Gemini + the rule engine. The key is read from `ANTHROPIC_API_KEY`, which you create and add to Render yourself. Without it Copilot answers deterministically from the same evidence. |
| Database | **Free Postgres later.** Everything is built to work on SQLite and on Postgres (`DATABASE_URL`); step-by-step Neon setup is part of Phase 12. Until then history-based modules start empty after a Render restart, and the UI says so. |

## 1. Current architecture (from the code, not from earlier plans)

```
 Browser ── HTTPS ──▶ Command center (Next.js 16.5, React 19.3, Tailwind 4, Recharts, three.js) ── Vercel
                         │ REST polling (2–5 s), operator key in X-Operator-Key header
                         ▼
                      Control plane (FastAPI, Pydantic 2, SQLAlchemy 2) ── Render free web service
                         │  SQLite on the ephemeral disk (PostgreSQL if DATABASE_URL is set)
                         │  Gemini (model chain) for RCA, deterministic rule engine as fallback
                         ▲ outbound HTTPS only (telemetry push every 2 s, job claim/result)
                      Recovery agent (Python, laptop) ── Docker SDK or process executor
                         │  local allowlist: restart_container | rollback_config | inject_failure
                         ▼
                      Demo app "shopfront-api" (FastAPI) + optional Prometheus (docker compose)
```

| Area | What exists |
|---|---|
| Frontend | 8 routes: `/` Command Centre, `/monitoring`, `/incidents` (+`/incidents/[id]`), `/investigation`, `/recovery`, `/lab`, `/history`, `/settings`. Central API client `frontend/lib/api.ts`, shared polling hook, operator sign-in dialog (key kept in sessionStorage, verified server-side). |
| Backend | 22 REST endpoints in `backend/app/api/routes.py` (listed in `docs/API.md`): health/status/metrics/history/services/logs, incidents + timeline + events, investigate/approve/reject/recover, operations, audit, inject-failure, auth verify, settings/thresholds, and 3 agent endpoints. |
| Database | 10 tables, created with `Base.metadata.create_all` (no migration tool): `incidents`, `evidence`, `diagnoses`, `approvals`, `recovery_operations`, `verifications`, `timeline_events`, `audit_log`, `metric_samples` (2 s samples, pruned after **120 min**), `settings`. |
| Auth | Three roles in practice: anonymous **viewer** (all GETs except audit), **operator** (`OPERATOR_API_KEY`, every write), **agent** (`AGENT_TOKEN`, agent endpoints only). Constant-time comparison; failed attempts rate-limited 10/min/IP; denials audited and pruned (24 h). |
| AI | `backend/app/ai/`: evidence collector (metrics, signals, health, logs, Prometheus, **similar past incidents**, previous attempts) → Gemini JSON-mode call → Pydantic schema → guardrails (citation grounding, allowlist, agreement with the rule engine) → stored diagnosis. Rule-based fallback when no key or on error. **There is no Anthropic/Claude integration.** `GEMINI_API_KEY` is not set on Render, so production diagnoses are rule-based. |
| Monitoring | Agent pushes psutil/Docker stats + synthetic-probe latency + logs; anomaly detector = static thresholds + z-score baseline with a confirmation window; correlation into one incident per service. |
| Recovery | Operator approval (expires, single-use) → job queue → agent claims → allowlist check → execute → verification (N consecutive healthy samples within a timeout) → recovered / recovery_failed → re-investigation. |
| Deployment | `render.yaml` (Blueprint, auto-deploy on `backend/` changes, generated secrets), Vercel project `sentinel-x-command-center` deployed from a git-free copy (git-author restriction on the Vercel team). |
| Env vars (names) | `ENVIRONMENT OPERATOR_API_KEY AGENT_TOKEN GEMINI_API_KEY GEMINI_MODELS CORS_ORIGINS CORS_ORIGIN_REGEX CLIENT_IP_HEADER DATABASE_URL CHAOS_TOKEN SENTINEL_API_URL EXECUTOR DEMO_APP_URL AGENT_ID PROMETHEUS_URL MAX_BODY_BYTES`, frontend `NEXT_PUBLIC_API_URL`. |
| Docs | README, ARCHITECTURE, CLAUDE.md, FIX_LOG, docs/API, DEPLOYMENT, PLAN, PRESENTATION, TEAM, TESTING. |

## 2. Feature classification

| Feature | Classification | Notes |
|---|---|---|
| Live monitoring, metrics history, logs | Fully functional | Single monitored service (`shopfront-api`) plus the platform's own components. |
| Anomaly detection + correlation | Fully functional | Thresholds editable live. |
| AI investigation (Gemini + guardrails) | Partially functional in production | Works locally with a key; production runs the rule engine because no `GEMINI_API_KEY` is configured. |
| Approval → recovery → verification | Fully functional | Verified live (CPU incident recovered in 13.6 s). |
| Incident history | Fully functional, **not durable in production** | SQLite on Render's free disk is wiped on restart/sleep. |
| Timeline of an incident | Fully functional | Real recorded events; basis for **Replay**. |
| Similar-incident lookup | Partially functional | Exists inside the evidence collector only; no search UI or API. Basis for **Knowledge**. |
| Config rollback | Fully functional | `rollback_config` restores the demo app's last good config. Basis for **deployment Rollback**. |
| Services/dependencies | Partially functional | `/api/services` lists 4 components with health; **no dependency relationships**. |
| Uncommitted SentinelArena redesign | Builds clean | 85 tests pass, lint/types/build clean, but never committed or deployed. |
| Dependency graph, blast radius | Not implemented | |
| Conversational assistant | Not implemented | |
| Deployment versions + regression detection | Not implemented | The demo app has no notion of a version. |
| Prediction / trends | Not implemented | Only 120 min of samples are kept. |
| Priority scoring | Not implemented | Only severity exists. |
| Resource optimisation | Not implemented | |
| Broken | None found | Known flaky test `test_SX020` (race; ~1 in 26 runs, documented in FIX_LOG). |

## 3. Technical problems and constraints that shape the upgrade

1. **Branding.** The prompt says FIXORA; the code says Sentinel X, and the uncommitted work renames it SentinelArena. One name must be chosen.
2. **Uncommitted redesign.** 48 files of someone else's work sit in the tree. Either the upgrade builds on it (it becomes part of the upgrade commits), or it is parked on its own branch first.
3. **AI provider.** The prompt says "use the existing Claude integration if one exists". None exists; the app uses Gemini. Adding Claude means a second AI client and an `ANTHROPIC_API_KEY` you would have to create and add to Render yourself.
4. **Durable data.** Knowledge, History, Predict and Replay are only as good as the stored history. On Render's free tier SQLite is wiped on every restart. A free PostgreSQL (for example Neon) via `DATABASE_URL` is already supported by the code; it needs an account only you can create.
5. **One real monitored service.** A dependency graph must not invent edges. The real relationships are: command center → control plane → database; agent → control plane; agent → shopfront-api; Prometheus → shopfront-api; shopfront-api's own internal parts (catalog, checkout/orders → payments provider client, cache). The plan makes those internal parts report their own health so the graph is real.
6. **No migration tool.** `create_all` adds new tables safely but never alters existing ones. The plan **only adds new tables** and changes no existing columns, so existing records are untouched and no migration framework is needed.
7. **Metric retention (120 min).** Too short for trends. The plan adds per-minute roll-ups kept 7 days.
8. **Cost and abuse.** An LLM chat endpoint needs its own rate limit (none exists for successful requests today).
9. **Open finding.** CSP is report-only (SEC-009); unchanged by this plan.

## 4. Proposed upgrade architecture (adapted to the real stack)

No new frameworks. Backend modules go in `backend/app/<module>/`, routes in a new `backend/app/api/fixora.py` router, pages in `frontend/app/<module>/`. Every module reads real data; anything without enough data says so.

| Module | Backend | Frontend |
|---|---|---|
| **Impact** | Declared topology (`backend/app/impact/topology.py`, only real relationships, each with criticality and business function) joined with live health (agent telemetry, a real `SELECT 1` DB check, demo-app per-component health). Graph traversal for upstream/downstream, blast radius, recovery priority. | `/impact`: SVG graph (no new dependency), click a node for upstream/downstream and blast radius. |
| **Copilot** | `POST /api/copilot/ask`. Intent → **read-only tools** (status, incidents, incident detail, metrics summary, operations, impact, predictions, knowledge search) → evidence bundle with IDs → Claude answer that must cite IDs (same grounding guardrail as RCA) → deterministic answer if no key/LLM error. No write tools at all; disruptive actions only via the existing approval workflow. Retrieved logs are wrapped and labelled as untrusted data. Rate limit per IP. Conversation stored per browser conversation id. | `/copilot`: chat with suggested questions, evidence chips linking to incidents/metrics, loading/error states. |
| **Rollback** | Demo app gets real versions: `v1` healthy, `v2` with a deliberate slow code path. New allowlisted agent action `deploy_version` (versions `v1`/`v2` only) that **actually restarts the demo app on that version** (same mechanism as the config file + restart). New `deployments` table; regression check compares p95/error rate/availability in a window before vs after each deploy; a regression opens an incident whose recommendation is `rollback_deployment`, which goes through the existing approval → job → verification path. | `/rollback`: version history, before/after comparison, "deploy v2 (demo)" in the Lab, approve rollback. |
| **Priority** | Pure function, documented weights: severity, affected services (from Impact), service criticality, customer-facing flag, urgency (age, status), recovery complexity (allowlisted vs manual). | `/priority`: ranked queue with score breakdown and reasons. |
| **Replay** | `GET /api/incidents/{id}/replay`: phases built from recorded timeline events, audit entries, operations, verifications, plus the metric window around the incident (roll-ups). | `/replay`: phase timeline with real timestamps and before/after charts. |
| **Predict** | Least-squares trend over per-minute roll-ups (30–60 min window); time-to-threshold only when the slope is positive, the fit is good (R² ≥ 0.6) and there are ≥ 10 points; recurrence from incident history. Labelled "predicted risk", never "will fail". | `/predict`: risk cards, trend charts with the fitted line, evidence. |
| **Knowledge** | Search and similarity over resolved incidents + diagnoses + verified recoveries + a versioned runbook file per failure category. Suggestions are re-checked against the current allowlist and state. | `/knowledge`: search, similar incidents, runbooks. |
| **Optimize** | Peak/p95/average CPU and memory from roll-ups vs limits (Docker mode) or host share (process mode); idle detection; savings only as estimates, money only if pricing env vars are set. Read-only; never changes infrastructure. | `/optimize`: recommendations with evidence, risk, "estimated" vs "verified" labels. |

Navigation: two groups. **Core operations**: Overview (`/`), Watch (`/monitoring`), Detect (`/incidents`), Intelligence (`/investigation`), Heal (`/recovery`), Verify (new `/verify`, verification records already in the DB), History (`/history`). **Advanced intelligence**: Impact, Copilot, Rollback, Predict, Priority, Replay, Optimize, Knowledge. The Lab and Settings stay.

## 5. Database changes (new tables only; nothing existing is altered or dropped)

| Table | Purpose |
|---|---|
| `metric_rollups` | 1-minute min/avg/max/p95 per service and metric, kept 7 days (Predict, Replay, Optimize, Rollback). |
| `deployments` | service, version, deployed_at, requested_by, operation_id, pre/post metric windows, verdict (`healthy` / `regression` / `pending`), linked incident. |
| `copilot_conversations`, `copilot_messages` | Question, answer, engine (LLM model or deterministic), cited evidence, latency. |

Impact topology, priority scores, predictions, knowledge similarity and optimisation results are computed on demand, not stored.

## 6. API additions (all GET routes are read-only; every write keeps the existing operator auth + audit)

`GET /api/impact/graph`, `GET /api/impact/{service}` · `POST /api/copilot/ask`, `GET /api/copilot/conversations/{id}` · `GET /api/deployments`, `POST /api/deployments` (operator, demo service only, versions allowlisted), `GET /api/deployments/{id}/comparison` · `GET /api/incidents/priority` · `GET /api/incidents/{id}/replay` · `GET /api/predictions` · `GET /api/knowledge/search?q=`, `GET /api/knowledge/similar/{incident_id}`, `GET /api/knowledge/runbooks` · `GET /api/optimize` · `GET /api/verifications`.
Agent protocol: one new allowlisted action `deploy_version` (params: `version` ∈ {v1, v2}); new incident recommendation `rollback_deployment` mapped to it. Existing endpoints keep their shapes.

## 7. Deployment risks

| Risk | Mitigation |
|---|---|
| Render auto-deploys any push touching `backend/` on `main` | All work stays on `upgrade/fixora`; production changes only after the full test pass, in one controlled merge. |
| Agent and backend must agree on the new `deploy_version` action | Old agents refuse unknown actions by their allowlist (safe failure); the laptop agent is restarted with the new code before the demo. |
| Free-tier SQLite loses history | Recommend `DATABASE_URL` (free Postgres). Without it every module still works but history-based ones start empty after a restart, and the UI says so. |
| LLM key not configured in production | Copilot and RCA fall back to deterministic answers, clearly labelled. |
| Bigger frontend bundle | New pages are separate routes; charts lazy-loaded. |

## 8. Implementation sequence

As requested: Phase 3 Impact → 4 Copilot → 5 Rollback → 6 Priority → 7 Replay → 8 Predict → 9 Knowledge → 10 Optimize → 11 full regression → 12 controlled deployment.
Each phase ends with: summary, files created/modified, APIs, DB changes, tests run and results, known limitations, next step.
Test baseline before any change: **backend 85 passed, 1 skipped**; frontend ESLint, TypeScript and production build clean.
