# FIXORA upgrade: phase log

One entry per phase, written when the phase is committed on `upgrade/fixora`. Production is not touched until Phase 12.
The audit and plan (Phases 1–2) are in [FIXORA_UPGRADE_AUDIT.md](FIXORA_UPGRADE_AUDIT.md).

## Phase 3: Impact (dependency map, blast radius, recovery order)

**What it does.** A new page, `/impact`, shows how the parts of the monitored storefront and of Sentinel X depend on
each other, with live health. Select any component to see what it relies on, what relies on it, and what would break
if it failed. When something is unhealthy, the page separates the *likely origin* (unhealthy, and nothing it depends on
is unhealthy) from *symptoms* (unhealthy because a provider is), and ranks origins by a documented impact score.

**Where the data comes from (nothing invented).**
- Connections: a declared map in `backend/app/impact/topology.py`. Every edge names the code that creates it, and a
  test fails if an edge has no evidence or points at a missing component.
- Component health: the demo app now measures its own parts over the last 30 s (`GET /components`: catalog, checkout,
  payments provider, order-DB pool, session cache, worker pool). The agent forwards that with its normal telemetry.
  Components with no traffic, or with telemetry older than 15 s, are shown as **unknown**.
- Sentinel database: a real `SELECT 1` with its latency. Agent and Prometheus: their real connection state.

**Files created**
- `backend/app/impact/__init__.py`, `topology.py`, `analysis.py`
- `backend/app/api/fixora.py` (router for all advanced-intelligence endpoints)
- `backend/tests/test_impact.py` (11 tests)
- `frontend/app/impact/layout.tsx`, `page.tsx`
- `docs/FIXORA_PHASE_LOG.md` (this file)

**Files modified**
- `demo-app/main.py`: records payment outcomes and order-DB waits; new `GET /components`
- `agent/main.py`: forwards `components` with each sample (empty when the app is down)
- `backend/app/schemas.py`: validated `ComponentTelemetry` (name pattern, max 20 components, max 10 metrics each)
- `backend/app/monitoring/ingest.py`: components are kept in memory only, not written to metric history
- `backend/app/main.py`: mounts the new router
- `frontend/lib/nav.ts`, `components/Shell.tsx`: navigation grouped into Core operations / Advanced intelligence / System
- `frontend/lib/api.ts`, `lib/types.ts`: `impact()`, `impactNode()` and their types
- `frontend/app/settings/page.tsx`: section number from the nav instead of a hard-coded 8
- `frontend/app/sitemap.ts`: routes come from the nav, so new pages are included automatically
- `docs/API.md`, `docs/FIXORA_UPGRADE_AUDIT.md` (your decisions recorded)

**APIs added**: `GET /api/impact`, `GET /api/impact/{node_id}` (public, read-only). Demo app: `GET /components`.

**Database changes**: none.

**Tests**
- Backend: 96 passed, 1 skipped (baseline was 85 passed, 1 skipped; +11 Impact tests).
- Frontend: ESLint clean, TypeScript clean, production build succeeds (`/impact` prerendered).
- Browser (local backend, agent and demo app): live health shown for every storefront part; selecting Checkout
  highlights its three providers and the storefront; checked at 1440 px, 800 px and 375 px (no page overflow,
  the map scrolls inside its card on phones); no console errors.
- Not exercised live: a real outage on the page. Injecting a fault needs the chaos token or operator key, which were
  not read. The outage logic (payments down → checkout and storefront affected, catalog unaffected, payments ranked
  first) is covered by backend tests.

**Known limitations**
- The map is declared in code, not discovered. It is exact for this project; a new service needs a new entry.
- Only one real monitored service exists (the demo storefront), so the map is small by design.
- Component health needs the updated demo app and agent; an older agent reports components as unknown.
- Production (Render/Vercel) still runs the previous version until Phase 12.

**Next**: Phase 4, Copilot with Claude (read-only tools, cited evidence, deterministic fallback when
`ANTHROPIC_API_KEY` is not set).

## Phase 4: Copilot (questions in plain English, answered from Sentinel's own data)

**What it does.** A new page, `/copilot`, where anyone viewing the dashboard can ask questions such as "What is
happening right now?", "Why did INC-0008 happen?" or "What breaks if the payments provider goes down?". Every answer
cites the data it used (`[C1]` chips that link to the page showing the same data) and lists the tools it ran. The
conversation is kept for the browser tab (7 days on the server).

**Two engines, same data.**
- **Claude** (`claude-opus-5-5` by default, `COPILOT_MODEL` to change) when `ANTHROPIC_API_KEY` is set on the backend.
  It runs a bounded tool loop (at most 4 model calls and 8 tool runs per question, effort `low`), with Anthropic's
  server-side refusal fallback switched on.
- **Deterministic** when there is no key, when today's AI budget is used up, or when Claude fails or declines. It
  picks tools by keyword and writes the answer from templates, still with citations. The page says which engine
  answered and why.

**Safety.**
- Eight tools, all read-only: system status, incident list, incident detail, recent logs, metric history, recovery
  operations, impact analysis, one component. There is no tool that approves, recovers, injects or runs anything;
  asking it to act gets an explanation of the operator approval workflow. A test checks that nothing is queued.
- Tool arguments are validated (strict schemas on Claude's side, checked again on ours); unknown tools are refused.
- Tool results reach Claude labelled as untrusted data; the system prompt forbids following instructions inside
  them. Log lines are stripped of control characters and length-limited.
- After every answer: citations to data that was never read are removed and flagged; uncited answers are flagged;
  any claim of having performed an action gets a correction appended.
- Cost and abuse limits: 8 questions per minute per client IP (429 after), at most `COPILOT_DAILY_LLM_LIMIT` (default
  100) Claude answers per day, then deterministic. The key is only read from the environment and never returned.

**Files created**
- `backend/app/copilot/__init__.py`, `tools.py`, `deterministic.py`, `claude.py`, `service.py`
- `backend/tests/test_copilot.py` (18 tests; Claude replaced by a scripted fake, so no API calls)
- `frontend/app/copilot/layout.tsx`, `page.tsx`

**Files modified**
- `backend/app/api/fixora.py` (3 endpoints), `schemas.py` (`CopilotAsk`), `config.py` (Copilot settings),
  `database/models.py` (2 tables), `main.py` (startup notice when the key is missing), `requirements.txt` (`anthropic`)
- `frontend/lib/nav.ts`, `components/Shell.tsx` (Copilot in Advanced intelligence), `lib/api.ts`, `lib/types.ts`
- `.env.example`, `render.yaml` (comment only), `docs/DEPLOYMENT.md`, `docs/API.md`

**APIs added**: `GET /api/copilot/status`, `POST /api/copilot/ask`, `GET /api/copilot/conversations/{id}`.

**Database changes**: two new tables, `copilot_conversations` and `copilot_messages`, created automatically at
startup. No existing table is changed.

**Tests**
- Backend: 114 passed, 1 skipped (Phase 3 ended at 96; +18 Copilot tests).
- Frontend: ESLint clean, TypeScript clean, production build succeeds (`/copilot` prerendered).
- Browser (local, no Anthropic key, so the deterministic engine): asked the payments what-if (answer with a
  citation chip, evidence link and "answered without AI" note); asked "Restart the container now" (declined with the
  workflow explained; no recovery operation was created); reloaded and the conversation came back; checked at
  phone width. Found and fixed a hydration mismatch in the conversation restore.
- **Not tested: a real Claude answer.** No `ANTHROPIC_API_KEY` is configured, so the Claude path is covered only by
  the tests with a scripted fake client. Check it once you add the key.

**Known limitations**
- The rate limit and daily budget are kept in memory per process: they reset when the backend restarts.
- The deterministic engine understands a fixed set of keywords; unusual questions get the overview plus a hint.
- Anyone who has a conversation id can read that conversation. The id is random and only stored in the tab that
  started it, but don't paste secrets into the Copilot.

**Next**: Phase 5, rollback of a bad deployment (real demo-app versions, regression detection, approval-gated
rollback with verification).

## Phase 5: Rollback (real releases, bad-deploy detection, approval-gated rollback)

**What it does.** The storefront now has two real releases. **v1** is the stable build. **v2** adds a promotions
lookup to checkout that is slow and fails on some orders: a realistic bad deploy. A new page, `/rollback`
(*Deployments* in the Advanced intelligence group), shows the running release, the last known good release, the
rollback target and the deployment history with a before/after comparison. An operator can deploy a release from there
(labelled **demo control**).

**How it works.**
1. *Deploy.* The backend queues `deploy_version`. The agent checks the version against its own allowlist (v1, v2), asks
   the demo app to stage it (`POST /admin/release`, chaos-token protected), restarts the app and reads `GET /version`.
   It reports success only if the app says it is running the requested release.
2. *Detect.* Every telemetry sample now carries the release the app reports. About 70 s after a deploy, the regression
   check compares the 120 s before (old release) with 10–70 s after (new release): regressed if the error rate rose by
   ≥ 5 points (and is ≥ 5%), p95 latency is ≥ 1.5× and ≥ +150 ms, or availability fell by ≥ 10 points. Fewer than 10
   samples on either side is *inconclusive*, never *clean*. A regression opens an incident or is added to the open one.
3. *Diagnose.* The evidence now includes the recent deploy. The rule engine names a new category,
   `deployment_regression`, and recommends `rollback_deployment` when a recorded deploy came shortly before the problem,
   the previous release is known, and there are no CPU/memory/config signals pointing elsewhere.
4. *Roll back.* Same workflow as every recovery: operator approval (single-use, 10 min), then the agent redeploys the
   previous release. The incident is only **recovered** when verification sees healthy metrics **and** the app
   reporting the previous release. A dashboard status change alone never counts.

**Safety.**
- `rollback_deployment` was added to both allowlists (`EXECUTABLE_ACTIONS` and the agent's `ALLOWED_ACTIONS`), and
  `deploy_version` to the agent only (a demo control, like `inject_failure`). A new test fails if the two drift.
- Only the two releases built into the demo app can be deployed. The version is checked by the API schema, the backend
  and the agent; nothing from the network becomes a command or a container name.
- Deploys are refused while an incident is active, so a deploy can't bypass the approval workflow. They are also
  refused while another operation runs or while the running release is unknown. Every refusal is audited.
- A rollback with no known target is refused (`409`) without using up the approval.

**Files created**
- `backend/app/deployments/__init__.py`, `service.py` (deploy, rollback target, regression check, evidence)
- `backend/tests/test_deployments.py` (9 tests, including the demo app's release switch)
- `frontend/app/rollback/layout.tsx`, `page.tsx`

**Files modified**
- `demo-app/main.py`: releases v1/v2 chosen at startup from `release.json`; v2's promotions step; `version` in
  `/health` and `/stats`; `GET /version`; `POST /admin/release`
- `agent/main.py`: `deploy_version` and `rollback_deployment` (versions v1/v2 only, verified via `/version`); sends
  `version` with telemetry; `DEMO_DATA_DIR` (local setting, process executor only)
- `backend/app/ai/schema.py` (action, category), `fallback.py` (deployment rule), `evidence.py` (deployment item),
  `gemini.py` and `guardrails.py` (action list taken from the schema instead of repeated), `investigator.py`
- `backend/app/recovery/service.py` (rollback target, version check in verification, deploy outcomes and timeouts),
  `monitoring/ingest.py` (regression check every 2 s), `incidents/service.py` (incident title), `schemas.py`
  (`version`, `DeployRequest`), `database/models.py` (`Deployment`), `api/fixora.py` (2 endpoints),
  `copilot/claude.py` (prompt lists the new action)
- `backend/tests/test_agent_allowlist.py` (+2 tests)
- Frontend: `lib/types.ts`, `lib/api.ts`, `lib/format.ts`, `lib/nav.ts`, `components/Shell.tsx`,
  `components/incident.tsx` (rollback can be approved), `app/recovery/page.tsx` (shows `v2 → v1`), `app/lab/page.tsx`
  (a link to the bad-deployment story)
- `docs/API.md`, `.env.example`

**APIs added**: `GET /api/deployments`, `POST /api/deployments` (operator). Demo app: `GET /version`,
`POST /admin/release`. New recovery action: `rollback_deployment`.

**Database changes**: one new table, `deployments`, created automatically at startup. Telemetry rows gain a `version`
field inside their existing JSON column. No existing table or row is changed.

**Tests**
- Backend: 125 passed, 1 skipped (Phase 4 ended at 114; +11). The deployment tests were run three times in a row to
  check for flakiness.
- Frontend: ESLint clean, TypeScript clean, production build succeeds (`/rollback` prerendered).
- **End to end with real processes** (an isolated local stack on ports 8020/8022 with its own database, throwaway
  keys generated for the test and then deleted, Gemini off so the rule engine answered, real agent, real demo app,
  real restarts):
  - deploy v2 → the agent confirmed "the app reports version v2"; an incident opened 4 s later
  - diagnosis (rule-based): `deployment_regression` → `rollback_deployment`, confidence 0.75
  - regression check: error rate 1.1% → 18.7%, p95 10 → 450 ms, availability 98.9% → 81.3% (21 and 30 samples) →
    regressed
  - recover before approval → `403`; approve → recover → the agent rolled back to v1
  - verification passed all 8 checks, including "Running release: expected v1, observed v1"
  - last known good = v1 (verified rollback)
  - The page was checked against that data at 1440 px and phone width (no overflow, no new console errors), and the
    incident page shows the deployment evidence and the "Roll back release + restart" approval.
- Your normal local stack (8000/8002) was restarted on the new code; it reports v1 and was not deployed to.
- Not tested: Gemini's own choice of `rollback_deployment` (its prompt and schema allow it, and the guardrails compare
  it with the rule engine); Docker executor deploys (same agent code path as the process executor).

**Known limitations**
- Two built-in releases only; this models a deploy, it does not build or ship real artifacts.
- Live anomaly detection often opens the incident before the 70 s regression check; the check then adds its
  comparison to that incident. Very small regressions below every rule are reported as *clean*.
- With the Docker executor the release file lives in the container's `/app/data`, so it survives restarts but not
  re-creating the container (which goes back to v1).
- The rollback target is the release before the latest recorded deploy; releases that were running before Phase 5
  have no recorded deploy, so they have no rollback target (shown as "—" with the reason).

**Next**: Phase 6, Priority.

## Phase 6: Priority (which incident first, and why)

**What it does.** A new page, `/priority` (Advanced intelligence), ranks incidents by a priority score from 0 to 100.
For each one it shows the score, a class (P1 respond now · P2 respond soon · P3 normal hours · P4 low), the points
behind every factor with the reason, the affected components, an investigation order and a recommended response. A
second tab scores recent incidents of every status.

**The score (fixed weights, published with every result).**

| Factor | Max | How |
|---|---|---|
| Severity | 25 | critical 25 · high 18 · medium 10 · low 4 |
| Affected components | 15 | 3 per affected component of the service: live health while the incident is active, otherwise the components named in its diagnosis |
| Service criticality | 15 | from the dependency map: critical 15 · high 11 · medium 7 · low 3 |
| Customer impact | 20 | customer-facing only: down 20 · error rate 6 + 14 × min(1, rate / 35%) · slow 10 · degraded 8 · resource pressure without a customer-visible symptom 4 |
| Operational urgency | 15 | recovery failed 15 · awaiting approval 12 · open/investigating 10 · rejected 8 · recovery running 4 · resolved 0; +1 per 5 minutes unresolved (max +3) |
| Recovery complexity | 10 | not diagnosed 5 · allowlisted action 2 · monitor only 1 · manual investigation 8; +2 per failed attempt; +1 if confidence < 50% |

Classes: P1 ≥ 70, P2 ≥ 50, P3 ≥ 30, P4 below. Ties go to the higher severity, then the older incident. A fact that is
not recorded scores 0 and says so; for example, a service missing from the dependency map gets no criticality or
customer points rather than a guess.

**Reproducible.** `score()` is a pure function. The API returns the `facts` it used, and a test recomputes the score
from them and gets the same result.

**Investigation order** comes from the Impact analysis (Phase 3): likely origins first (unhealthy while nothing they
depend on is), then symptoms. **Recommended response** follows from the incident's state and diagnosis, and only ever
points to the approval workflow ("…approve 'Restart the demo application container' in the Recovery Centre. Nothing
runs without that approval.").

**Copilot.** A new read-only tool, `get_incident_priority`, lets the Copilot explain the ranking. Its system prompt says
scores are computed by the backend and must never be changed, invented or used to override approval. "Which incident
should we handle first, and why?" is now a suggested question.

**Files created**
- `backend/app/priority/__init__.py`, `scoring.py`
- `backend/tests/test_priority.py` (8 tests)
- `frontend/app/priority/layout.tsx`, `page.tsx`

**Files modified**
- `backend/app/api/fixora.py` (`GET /api/priority`), `copilot/tools.py` (new tool), `copilot/deterministic.py`
  (routing and answer), `copilot/claude.py` (prompt rule), `copilot/service.py` (suggested question)
- `backend/tests/test_copilot.py`: the pinned list of read-only tools now includes `get_incident_priority` (the test still
  requires every tool to be read-only and strict)
- `frontend/lib/types.ts`, `lib/api.ts`, `lib/nav.ts`, `components/Shell.tsx`
- `docs/API.md`

**APIs added**: `GET /api/priority`. (The plan said `/api/incidents/priority`; that path would collide with
`/api/incidents/{id}`, which only accepts numbers and would answer 422.)

**Database changes**: none. Scores are computed on request, not stored.

**Tests**
- Backend: 133 passed, 1 skipped (Phase 5 ended at 125; +8), run twice.
- Frontend: ESLint clean, TypeScript clean, production build succeeds (`/priority` prerendered).
- Your local stack: `GET /api/priority?scope=all` scored your 5 most recent real incidents (for example INC-0007,
  recovered, 67 P2: critical, customer-facing, service unavailable). No incident was active, so the active queue was
  empty.
- Live incident (the isolated local stack again: own database, throwaway keys deleted afterwards, rule-based
  diagnosis): one `error_storm` injection produced INC-0001 scored **82, P1**: severity 25, affected 9 (checkout,
  payments provider, storefront, from live component health), criticality 15, customer 19 (33% of requests failed),
  urgency 12 (awaiting approval), complexity 2 (restart recommended). Investigation order: Payments provider (likely
  origin), then Checkout and the storefront (symptoms). The Copilot's answer cited the same numbers, and no operation
  other than the injection existed afterwards.
- Page checked at 1440 px and 375 px (no overflow), tab switch, no new console errors.

**Known limitations**
- One monitored service means at most one active incident at a time (new signals are correlated into it), so the
  active queue usually has one entry. The ranking itself handles any number and is tested with several.
- The weights are a documented judgment, not learned from data. Changing them means changing `scoring.py` and its tests.
- Urgency grows with time open, so an active incident's score can rise by up to 3 points while you watch;
  `computed_at` is returned with every result.
- Affected components for resolved incidents come from the diagnosis, which usually names only the service itself.

**Next**: Phase 7, Replay (an incident's recorded timeline from normal state to final status).

## Phase 7: Replay (incident investigation timeline)

**What it does**: `/replay` reconstructs one incident step by step from what was recorded, and only that. The 11
steps follow the brief (normal state → metric changes → detection → created → AI investigation → root cause →
recommendation → approval → execution → verification → final status). Each step is `recorded` (with its real
timestamp), `not_reached` (incident still open), `not_applicable` (for example no approval because it resolved by
itself) or `unavailable` (the data was deleted). Play/pause/step controls move a cursor through the steps; the charts
mark each step and later events fade out. Also shown: the six durations, before/after metrics from the verification,
related records (demo controls just before detection, deployments, the previous and next incident on the service),
every recorded event in order, and, for a signed-in operator only, the audit rows. Incident pages link to it
("Replay step by step").

**How the steps are found** (all in `backend/app/replay/service.py`)
- Normal state: median of the healthy samples between 5 min and 15 s before detection (at least 3).
- Metric changes: the start of the unbroken run of out-of-threshold samples that ended in detection, so an isolated
  earlier blip is not counted. If no single sample crossed a fixed threshold, the step says detection came from the
  statistical rule.
- Detection uses the incident's `detected_at`; "created" uses the timestamp of the `detected` event written right
  after it. The recommendation is never shown before the diagnosis it belongs to.
- Everything else comes from the diagnosis, approval, recovery-operation and verification rows.

**Files created**
- `backend/app/replay/__init__.py`, `service.py`
- `backend/tests/test_replay.py` (9 tests)
- `frontend/app/replay/layout.tsx`, `page.tsx`

**Files modified**
- `backend/app/database/models.py`: new table `IncidentMetricArchive`
- `backend/app/monitoring/ingest.py`: archives incident windows before retention deletes samples
- `backend/app/api/fixora.py`: the two replay endpoints
- `frontend/components/MetricChart.tsx`: optional step markers, fixed time range and seconds on the axis (existing
  charts unchanged)
- `frontend/components/IncidentWorkspace.tsx` (Replay link), `lib/types.ts`, `lib/api.ts`, `lib/nav.ts`,
  `components/Shell.tsx`
- `docs/API.md`

**APIs added**: `GET /api/incidents/{id}/replay` (public), `GET /api/incidents/{id}/replay/audit` (operator key).

**Database changes**: one new table, `incident_metric_archive` (incident id, archive time, window, bucket size,
sample count, points). Created by `create_all`; no existing table or row is changed.

**Tests**
- Backend: 142 passed, 1 skipped (Phase 6 ended at 133; +9).
- Frontend: ESLint clean, TypeScript clean, production build succeeds (`/replay` prerendered).
- Your local stack: INC-0001 replays with 9 of 11 steps recorded. Its metric samples were deleted before Phase 7
  existed, so "normal state" and "metric changes" say *data unavailable* and the charts say why; the other steps,
  durations (2m 28s total), before/after (CPU 100% → 3.3%) and 14 events come from its records.
- Isolated local stack (own database, throwaway keys, deleted afterwards): 60 s healthy baseline, `cpu_hog`
  injected, approved, restarted, verified. The replay had all 11 steps recorded and in time order: 29 healthy
  baseline samples, first breach (CPU 98.3%) 4 s before detection, recovered after 14 s; 70 stored samples charted;
  before/after CPU 100% → 3.4%, p95 311 ms → 10 ms; both injection events linked as demo controls. Audit endpoint:
  401 without the key; with it, approve, recover, dispatch and execute.
- This run found a real problem, now fixed and covered by a test: "metric changes" had picked an isolated 11% error
  blip from the healthy baseline, 73 s before the real spike.
- Page checked at 1440 px and 375 px (no overflow), playback, step selection, zoom toggle.
- Not checked in the browser: the signed-in audit list. Reading the test key to type it into the sign-in form was
  blocked by a permission rule, so that view was verified through the API only.

**Known limitations**
- Old incidents (before Phase 7) have no metric history; only new incidents get archived windows.
- Archived windows keep the worst value per bucket (up to 300 points), not every sample.
- "Metric changes" uses today's thresholds; if thresholds were changed since, that step reflects the current ones.
- The `/copilot` page logged a hydration warning in dev during an earlier load; to look at in Phase 11 (Regression).

**Next**: Phase 8, Predict.

## Phase 8: Predict (early warning from recorded trends)

**What it does**: `/predict` looks at the recorded CPU, memory, p95 latency and error-rate history of each service and
says whether a metric is trending towards its threshold. It keeps three things visibly apart:
- **Confirmed incidents**: opened by Sentinel and still active. These are happening.
- **Detected anomalies**: samples already over a threshold (or failing health checks) in the last 5 minutes.
- **Predicted risks**: a statistically significant rising trend. Not an incident, and it may not happen.

Each service gets a risk score out of 100 with the reason for every point, one trend chart per metric (observed
average, fitted line, projection only when defensible, threshold), its incident history for 7 days, and the early
warnings recorded in the last 24 h. Windows: 15 min, 1 h, 6 h, 24 h. The page says plainly that no accuracy figure is
shown because it has not been measured. The Copilot can answer "is anything trending towards a problem?" with a new
read-only tool.

**Method** (`backend/app/predict/service.py`, model `trend-ols-v1`, deterministic, no AI)
- Ordinary least squares on bucket averages: 15 s buckets of raw samples for 15 min; 1, 3 and 12 min buckets of
  per-minute roll-ups for 1 h, 6 h and 24 h.
- A trend counts only if |slope| ≥ 2 standard errors and the line moves a minimum amount (CPU/memory 5 points, latency
  50 ms, error rate 2 points). A rise must continue in the most recent half of the window, otherwise it is shown as
  "changed direction". After a restart (uptime went down) only data since the restart is fitted.
- Time to threshold only when the trend is rising, R² ≥ 0.6, there are ≥ 10 points, and the crossing falls within the
  time span actually observed (no extrapolation beyond what was seen). It is a range: slope ± 2 standard errors,
  widened to include the estimate from the recent half.
- Risk score: projected crossing (max 45), distance to threshold (max 20), recent threshold breaches (max 15),
  incidents on the service in 7 days (max 20). Levels: High ≥ 60, Elevated ≥ 35, Low ≥ 15, Minimal.
- Early warning: when a defensible estimate says a threshold is under an hour away, a timeline event
  `early_warning` is written ("Predicted risk … (not an incident) … A trend estimate, not a certainty"). At most one per
  service and metric every 30 min. It never opens an incident and never triggers recovery.

**Files created**
- `backend/app/predict/__init__.py`, `stats.py` (least squares, percentile), `rollups.py` (per-minute roll-ups),
  `service.py` (trends, risk, early warnings)
- `backend/tests/test_predict.py` (17 tests)
- `frontend/app/predict/layout.tsx`, `page.tsx`, `frontend/components/TrendChart.tsx`

**Files modified**
- `backend/app/database/models.py`: new table `MetricRollup`
- `backend/app/monitoring/ingest.py`: roll-ups written in the existing once-a-minute prune step, before old samples
  are deleted; early-warning check in its own transaction so a failure there cannot affect monitoring
- `backend/app/api/fixora.py`: `GET /api/predictions`
- `backend/app/copilot/tools.py`, `deterministic.py`, `claude.py`, `service.py`: read-only `get_predicted_risks` tool,
  routing, answer text, prompt rule, suggestion
- Demo scenario `gradual_leak` (slow memory drift, stops at 85% of the budget) so predictions can be shown:
  `demo-app/main.py`, `agent/main.py` (allowlist), `backend/app/schemas.py`, `frontend/lib/types.ts`,
  `frontend/lib/format.ts`, `frontend/app/lab/page.tsx`
- `frontend/lib/types.ts`, `lib/api.ts`, `lib/nav.ts`, `components/Shell.tsx`, `docs/API.md`,
  `backend/tests/test_copilot.py`

**APIs added**: `GET /api/predictions?window=15|60|360|1440` (public, read-only; any other window → 422).

**Database changes**: one new table, `metric_rollups` (service, minute, sample count, min/avg/max/p95 per metric and
uptime; unique per service and minute; kept 7 days). Created by `create_all`; no existing table or row is changed.
Raw samples are still deleted after 120 min as before.

**Tests**
- Backend: 159 passed, 1 skipped (Phase 7 ended at 142; +17).
- Frontend: ESLint clean, TypeScript clean, production build succeeds (`/predict` prerendered).
- Page checked at 1440 px and 375 px (no horizontal overflow).
- Your local stack: all metrics stable; shopfront-api scores Low only because of its incident history.
- Isolated local stack (own database, throwaway keys, deleted afterwards), `gradual_leak` injected after a 2 min
  baseline: "rising" after 1.5 min (no estimate yet, span too short); first estimate 8.5 min after injection, about
  9 min to 75%; early warning written 30 s later; risk rose from Elevated to High; at 19 min memory crossed 75%, it
  became a detected anomaly and Sentinel opened INC-0001 (memory pressure), which was approved, restarted and
  verified as recovered.
- The run found two real problems, both fixed and covered by tests:
  1. The first estimate's range (9.0–9.8 min) did not contain what happened (crossing about 8.5 min later). The flat
     baseline pulled the slope down and neighbouring samples made the standard error too small. The range now also
     includes the recent-half estimate (test fails without the fix).
  2. Right after the restart, memory at 9% was reported as "Rising +2.3%/min" because the fit mixed pre- and
     post-restart data. Now only post-restart data is fitted and a rise must continue in the recent half.
  One run is not an accuracy measure, and none is claimed.

**Known limitations**
- A straight line assumes the recent pattern continues; restarts, traffic changes and fixes break it.
- Neighbouring samples are correlated, so the significance test is optimistic. It is a filter, not a proof.
- Thresholds, minimum changes and score weights are fixed values, not learned.
- Restart detection in the 1 h+ windows only works for roll-ups written after this change (older ones have no uptime).
- Only one monitored service in the demo, so recurrence and cross-service patterns are thin.
- On Render's free SQLite disk, roll-ups (like everything else) are lost on redeploy until Postgres is added
  (Phase 12).
- A running agent must be restarted to accept `gradual_leak` (done on your local stack).

**Next**: Phase 9, Knowledge.

## Phase 9: Knowledge (what Sentinel learned from past incidents)

**What it does**: `/knowledge` turns the incidents Sentinel already stored into something you can use:
- **Search** past incidents and runbooks by keywords (for example "payments config" or "INC-0005"). Each result shows
  the words it matched.
- **Similar incidents**: pick an incident and see the most similar other ones, with a 0–100 score and why.
- **Suggested actions, checked now**: what was verified to work on similar incidents, plus the runbook for this kind
  of failure. Each suggestion is re-checked against today's conditions and gets a state: *can be proposed for
  approval*, *possible, with cautions*, *not usable now*, *manual step* or *incident already resolved*, with the
  reason for every check.
- **Failure patterns**: per kind of failure, how often it happened (and if it repeats), typical signals, which actions
  ran and how often verification passed or failed, and the median time to a verified recovery.
- **Runbooks**: one procedure per failure category.

Every incident page has a new **Seen before** panel with the top similar incidents and suggestions. The AI
investigation now gets the most similar *earlier* incidents as evidence, and the Copilot can answer "has this happened
before, and what fixed it?".

**Safety rules built in**
- Only a recovery whose **verification passed** counts as a success. An action that ran but was not verified does not
  count, and a job that never ran is ignored (tests check both).
- An old fix is never assumed safe. Each suggestion is re-checked against: the allowlist, whether the incident is
  waiting for a decision, whether the *current* diagnosis proposes the action (the approval API refuses anything else),
  the rollback target for a release rollback, earlier failed attempts on this incident, the failure category and
  release of the past successes, and whether the agent is connected.
- Knowledge only reads. It has no endpoint or Copilot tool that approves, starts or runs anything; "can be proposed
  for approval" still needs an operator's approval in the Recovery Centre.
- Runbooks contain no shell commands or container names (a test enforces it) and name only allowlisted actions.
- Text from past incidents is passed to the Copilot as untrusted data, like logs.

**Method** (`backend/app/knowledge/service.py`, deterministic)
- Search: keyword match with field weights (title and category count more than summaries) and rarer words counting
  more; common question words ("what", "fixed", "before") are ignored.
- Similarity, 100 points: same failure category 40, shared anomaly signals 30, same service 10, shared words in title,
  cause and summary 20 (the service name is left out). Strong ≥ 70, partial ≥ 45, shown from 25.

**Files created**
- `backend/app/knowledge/__init__.py`, `service.py`, `runbooks.py`
- `backend/tests/test_knowledge.py` (17 tests)
- `frontend/app/knowledge/layout.tsx`, `page.tsx`, `frontend/components/knowledge.tsx`, `KnowledgePanel.tsx`

**Files modified**
- `backend/app/ai/evidence.py`: past-incident evidence now picks the most similar earlier incidents (any service)
  instead of the last five on the same service, and says what was verified
- `backend/app/api/fixora.py`: the knowledge endpoints
- `backend/app/copilot/tools.py`, `deterministic.py`, `claude.py`, `service.py`: read-only `search_knowledge` and
  `get_similar_incidents` tools, routing, answers, prompt rule, suggestion
- `frontend/components/IncidentWorkspace.tsx` (Seen before panel), `lib/types.ts`, `lib/api.ts`, `lib/nav.ts`,
  `components/Shell.tsx`, `docs/API.md`, `backend/tests/test_copilot.py`

**APIs added** (all public and read-only): `GET /api/knowledge`, `GET /api/knowledge/search?q=`,
`GET /api/knowledge/similar/{id}`, `GET /api/knowledge/runbooks`, `GET /api/knowledge/runbooks/{category}`.

**Database changes**: none. Knowledge is computed from the existing incidents, diagnoses, recovery operations and
verifications; runbooks are a versioned file in the code (version `2026-12-06.1`).

**Tests**
- Backend: 176 passed, 1 skipped (Phase 8 ended at 159; +17). Two of the new tests were checked by breaking the rule
  they guard (counting unverified attempts; skipping the "proposed by the diagnosis" check): both then fail.
- Frontend: ESLint clean, TypeScript clean, production build succeeds (`/knowledge` prerendered).
- Pages checked at 1440 px and 375 px (no horizontal overflow). The first version squeezed incident titles in the
  narrow Seen before panel; fixed.
- Your local stack: 9 incidents, 7 verified recoveries, 6 failure patterns; "payments config" finds INC-0005 first.
- Isolated local stack (own database, throwaway keys, deleted afterwards), `memory_leak` injected twice:
  1. INC-0001: nothing similar yet; restart suggested from the runbook only ("no verified success on a similar
     incident"), approved, recovered and verified.
  2. INC-0002: INC-0001 found as strongly similar (85/100); restart *can be proposed for approval*, with every check
     passed (same kind of failure, same release, agent online). The investigation evidence cited INC-0001 as verified.
  3. Policy cross-check: approving `rollback_config`, which the diagnosis did not propose, was refused by the API
     (400), matching what Knowledge showed.
  4. The Copilot answered "has INC-0002 happened before?" with the caveat, the similar incident and the checked
     suggestion. After recovery both suggestions became *incident already resolved*.
- The run showed the investigation scored INC-0001 at 31/100 but the page at 85/100. That is because the evidence is
  collected before the new incident has a diagnosis; the evidence text now says the category was not compared yet.

**Known limitations**
- Keyword search, not meaning: "RAM" does not find "memory" unless the word appears. No embeddings were added.
- Similarity weights are fixed choices, not learned.
- With one monitored service, most incidents share the "same service" points.
- Only the newest 500 incidents are searched (the page says how many are left out).
- Runbooks change only through code review; there is no in-app editor.
- On Render's free SQLite disk, the history Knowledge learns from is lost on redeploy until Postgres is added
  (Phase 12).

**Next**: Phase 10, Optimize.
