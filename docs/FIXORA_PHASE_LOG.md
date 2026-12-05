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
