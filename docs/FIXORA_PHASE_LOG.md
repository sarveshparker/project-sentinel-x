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
