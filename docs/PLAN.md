# PROJECT SENTINEL X — Build Plan

> Autonomous AI Site Reliability Engineer · TRIVORA 2026 · *Don't just monitor systems. Make them resilient.*

## 1. System architecture

```
                         PUBLIC CLOUD                                       PRESENTER LAPTOP (local, trusted)
 ┌──────────────────────────┐     HTTPS      ┌───────────────────────────┐            ┌────────────────────────────────────────┐
 │ Command Center (Next.js) │ ─────────────▶ │ Sentinel Control Plane    │ ◀───────── │ Sentinel Recovery Agent (Python)       │
 │ Vercel                   │  REST + poll   │ FastAPI · Render          │  outbound  │  • synthetic traffic + health probes   │
 │  • dashboards / charts   │                │  • anomaly detection      │  HTTPS     │  • reads container stats + logs        │
 │  • approve / reject      │                │  • incident lifecycle     │  (pull)    │  • queries Prometheus (if running)     │
 └──────────────────────────┘                │  • AI investigation       │            │  • pushes telemetry every 2 s          │
                                             │    (Gemini + rule-based)  │            │  • pulls APPROVED jobs only            │
                                             │  • approvals + audit      │            │  • local allowlist + fixed container   │
                                             │  • recovery verification  │            └──────────────┬─────────────────────────┘
                                             │  • SQLite                 │                           │ Docker SDK (local socket)
                                             └─────────────▲─────────────┘            ┌──────────────▼─────────────────────────┐
                                                           │ Gemini API               │ docker compose                          │
                                                           ▼                          │  • demo-app (FastAPI, monitored target) │
                                                    Google Gemini                     │  • Prometheus (scrapes demo-app)        │
                                                                                      └────────────────────────────────────────┘
```

**Key security decision:** the public backend never touches Docker and accepts no commands from the AI. The local agent
connects *outbound* to the backend, so nothing on the laptop is exposed to the internet. It only runs jobs that a human operator
has approved, and it checks those jobs against its own allowlist and fixed container name before it runs anything.

The same code runs fully locally: point the agent at `http://localhost:8000` instead of the Render URL.

## 2. Folder structure

```
project-sentinel-x/
├── frontend/            Next.js command center (Member 1)
│   ├── app/             pages: / services incidents investigation recovery history settings
│   ├── components/      UI kit, charts, status badges
│   ├── hooks/           usePoll, useOperatorKey
│   └── lib/             api.ts (centralized API client), types.ts, format.ts
├── backend/             FastAPI control plane (Member 2 + Member 3)
│   ├── app/
│   │   ├── api/         REST routers (public, operator, agent)
│   │   ├── monitoring/  telemetry ingest, metrics store, self-metrics
│   │   ├── anomaly/     threshold + statistical detection, dedup/correlation
│   │   ├── ai/          Gemini client, prompt, schema, guardrails, rule-based fallback
│   │   ├── recovery/    allowlist, approvals, job queue, verification
│   │   ├── incidents/   lifecycle service + timeline
│   │   └── database/    SQLAlchemy models + session
│   └── tests/           pytest suite
├── agent/               local recovery agent (Member 4)
├── demo-app/            the monitored application + controlled failure scenarios (Member 4)
├── monitoring/          prometheus.yml
├── docs/                PLAN, API, TESTING, TEAM, PRESENTATION
├── docker-compose.yml   demo-app + prometheus
├── render.yaml          backend deployment blueprint
├── README.md · ARCHITECTURE.md · CLAUDE.md · .env.example · .gitignore
```

## 3. Required software

| Tool | Version | Why |
|---|---|---|
| Docker Desktop | 4.x | runs demo-app + Prometheus; real container restarts |
| Python | 3.12+ (3.14 tested) | backend, agent, demo-app |
| Node.js | 20+ (22 tested) | Next.js frontend |
| Git + GitHub account | — | source control, Vercel/Render deploys |
| Gemini API key | — | AI investigation (optional; rule-based fallback otherwise) |
| Vercel + Render accounts | free tiers | cloud deployment |

## 4. macOS installation commands

```bash
# 1. Docker Desktop (Apple Silicon) — or download from https://www.docker.com/products/docker-desktop/
#    Open Docker.app once after installing so the engine starts.
# 2. Python deps
cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cd ../agent && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
# 3. Frontend deps
cd ../frontend && npm install
```

## 5. Team task allocation

| Member | Role | Owns | Interface contract |
|---|---|---|---|
| 1 | Frontend | `frontend/` — all 7 pages, charts, API client | `frontend/lib/types.ts` mirrors `backend/app/schemas.py` |
| 2 | Backend | `backend/app/api`, `incidents`, `database`, `tests` | REST API in `docs/API.md` |
| 3 | AI Engine | `backend/app/ai` — prompt, schema, guardrails, fallback | `investigate(EvidenceBundle) -> Diagnosis` |
| 4 | DevOps | `demo-app/`, `agent/`, `monitoring/`, compose, Render/Vercel | agent protocol: `/api/agent/*` in `docs/API.md` |

## 6. 24-hour roadmap

| Hours | Phase | Done when |
|---|---|---|
| 0–2 | Foundation | repo, env files, frontend + backend boot |
| 2–5 | Core backend | demo-app, DB models, incident APIs |
| 5–8 | Monitoring | agent telemetry, Prometheus, anomaly → incident |
| 8–12 | AI | Gemini diagnosis + guardrails + rule-based fallback |
| 12–16 | Self-healing | inject → approve → restart → verify → record |
| 16–19 | Frontend | all pages live against the API |
| 19–21 | Cloud | Render backend + Vercel frontend, public URLs tested |
| 21–23 | Final testing | full checklist, security checks, rehearsal x3 |
| 23–24 | Presentation | slides, judge Q&A, backup video recording |

## 7. Main technical risks

| Risk | Mitigation |
|---|---|
| Docker not installed / engine not running on the demo laptop | agent has a **process mode** that supervises demo-app as a local process (real restart, clearly labelled) |
| Gemini quota, network, or model change during judging | deterministic rule-based diagnosis, labelled `rule-based`; model name in env var |
| Render free tier sleeps (cold start ~50 s) and loses the SQLite DB on restart | open the dashboard 2 min before presenting; documented limitation; Postgres is the upgrade path |
| Venue Wi-Fi blocks outbound traffic | run the whole stack locally (agent → `localhost:8000`) |
| Python GIL makes CPU-hog latency less dramatic on fast laptops | thresholds configurable live from the Settings page |
| AI hallucinating evidence | evidence IDs + grounding check that drops citations to evidence that does not exist; action allowlist |

## 8. Implementation checklist (status as of Dec 5, 2026)

- [x] Inspect directory (HACKTHON contained only the brief PDF)
- [x] Repo, `.gitignore`, `.env.example`, `CLAUDE.md`
- [x] demo-app with health, metrics, traffic endpoints, 5 failure scenarios
- [x] backend: DB, incident lifecycle, all required endpoints, CORS
- [x] agent: telemetry push, job pull, local allowlist, docker + process executors
- [x] anomaly detection with confirmation window, z-score baseline, dedup/correlation
- [x] AI investigation: Gemini model chain + guardrails + rule-based fallback
- [x] approval → recovery → verification, failed-recovery escalation
- [x] frontend: all 7 pages + incident detail
- [x] 29 backend tests passing · frontend lint/types/build clean
- [x] docs: README, ARCHITECTURE, API, TESTING, TEAM, DEPLOYMENT, PRESENTATION
- [ ] Install Docker Desktop → run `docker compose up --build` → verify Docker executor + Prometheus scraping
- [ ] Add `GEMINI_API_KEY` → verify a Gemini-authored diagnosis
- [ ] Push to GitHub → deploy Render + Vercel → run the verification checklist in DEPLOYMENT.md
- [ ] Rehearse the 5-minute demo 3x; record a backup video
