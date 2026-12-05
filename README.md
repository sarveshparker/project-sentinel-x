# PROJECT SENTINEL X · SentinelArena

**Detect. Understand. Recover. Verify.** An operations platform that doesn't just watch infrastructure: it
understands failures, takes authorized action and proves recovery.

Built for TRIVORA 2026 (Project Sentinel challenge). Sentinel X watches a running application, detects abnormal
behaviour, investigates it with Gemini using real metrics and logs, explains the root cause with cited evidence,
recommends an allowlisted recovery action, waits for human approval, executes the action through a local agent,
and **verifies** that the service recovered before marking the incident resolved.

```
DETECT → INVESTIGATE → DIAGNOSE → RECOMMEND → APPROVE → EXECUTE → VERIFY → RECORD
```

## Features

| Area | What it does |
|---|---|
| Monitoring | Resource usage (Docker stats or psutil), synthetic user traffic (p50/p95 latency, error rate, availability), health checks, application logs, Prometheus queries |
| Anomaly detection | Static thresholds with an N-consecutive-sample confirmation window, plus a statistical z-score against a learned healthy baseline. Ongoing failures are correlated into one incident, never duplicated |
| AI investigation | Gemini with constrained JSON output and a configurable model chain. Every claim must cite an evidence ID |
| AI evaluation | Guardrails remove invented citations, enforce the action allowlist, block repeating a failed action, and compare against an independent rule engine. Confidence is adjusted accordingly |
| Fallback | A deterministic rule-based diagnosis, clearly labelled `rule-based`, takes over when Gemini is unavailable |
| Safe recovery | Human approval (single-use, 10-minute TTL), server-side operator auth, allowlisted actions, a fixed container identity, execution timeouts, and an audit log |
| Verification | 5 consecutive healthy samples after the restart, a fresh-process check, and real before/after metrics. Failures are reported honestly and re-investigated |
| SentinelArena UI | 8 sections on a navigation rail: Command Centre, Live Monitoring, Incidents (+detail), AI Investigation, Recovery Centre, Failure Injection Lab, Incident History, Settings. Parchment/emerald/marigold design; crimson only for critical states, with a site-wide critical-incident banner. Recovery needs a second confirmation |
| Failure Injection Lab | Inject CPU load, memory pressure, API latency (exhausted DB connection pool), stop the test application, plus upstream failures and a bad config push (restart alone fails, so rollback is needed) |

## Tech stack

Next.js 16 · TypeScript · Tailwind CSS 4 · Recharts · Lucide | FastAPI · Pydantic · SQLAlchemy · SQLite |
Gemini API (REST) | Prometheus · prometheus-client · psutil | Docker · Docker Compose · Docker SDK | Vercel · Render

## Repository layout

```
frontend/      Next.js command center
backend/       FastAPI control plane (api, monitoring, anomaly, ai, recovery, incidents, database, tests)
agent/         Local recovery agent (the ONLY component with Docker access)
demo-app/      The monitored application + controlled failure scenarios
monitoring/    prometheus.yml
scripts/       demo_flow.py: end-to-end smoke test of the self-healing loop
docs/          PLAN · API · TESTING · TEAM · PRESENTATION · DEPLOYMENT
```

Architecture and security design: [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Quick start (one command)

```bash
git clone <your-repo-url> project-sentinel-x && cd project-sentinel-x
./scripts/start.sh
```

That single command:

1. creates `.env` from the template and fills `OPERATOR_API_KEY`, `AGENT_TOKEN` and `CHAOS_TOKEN` with random values
   (`scripts/init_env.py`: never overwrites an existing value, never prints one)
2. creates `.venv` and installs the backend + agent dependencies, and installs the frontend's (only when they change)
3. starts the control plane, the recovery agent (which runs the demo app) and the command center on free ports,
   opens the dashboard and copies the operator key to your clipboard for **Operator sign-in**

Ctrl+C stops everything. Logs are in `.logs/`. Needs Python 3.12+ and Node.js 20+. Uses Docker for the demo app and
Prometheus if Docker is running, otherwise process mode (labelled `executor: process`). Options: `BACKEND_PORT`,
`FRONTEND_PORT`, `DEMO_PORT`, `NO_OPEN=1`, `NO_CLIPBOARD=1`.

The manual steps below do the same thing by hand.

## Installation (macOS)

Prerequisites: **Python 3.12+**, **Node.js 20+**, **Git**, and **Docker Desktop** (recommended; see *No Docker?* below).

```bash
git clone <your-repo-url> project-sentinel-x && cd project-sentinel-x

# 1. Secrets: creates .env from the template and fills OPERATOR_API_KEY, AGENT_TOKEN, CHAOS_TOKEN with random values
python3 scripts/init_env.py
# optional: GEMINI_API_KEY from https://aistudio.google.com/apikey

# 2. Python (backend + agent share one venv)
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt -r agent/requirements.txt

# 3. Frontend
cd frontend && cp .env.example .env.local && npm install && cd ..
```

## Running locally (4 terminals)

```bash
# Terminal 1: demo environment (monitored app + Prometheus)
docker compose up --build

# Terminal 2: control plane → http://localhost:8000 (API docs at /docs)
.venv/bin/uvicorn app.main:app --app-dir backend --port 8000

# Terminal 3: recovery agent (auto-detects the Docker container)
.venv/bin/python agent/main.py

# Terminal 4: command center → http://localhost:3000
cd frontend && npm run dev
```

**No Docker?** Skip terminal 1 and set `PROMETHEUS_URL=` (empty) in `.env`. The agent falls back to the
**process executor**: it runs the demo app as a supervised local process, and "restart" kills it and starts a fresh process.
Every screen labels which executor is in use. Everything else works the same.

## Demo instructions (the 2-minute self-healing run)

1. Open the dashboard. The banner reads **All systems operational**, and the charts show a healthy baseline. Wait about 60 s after starting so the statistical baseline can learn.
2. Click **Operator sign-in**, then enter your name and `OPERATOR_API_KEY`.
3. Open the **Failure Injection Lab**, click **Inject CPU load**, then **Confirm injection**.
4. Within about 6–10 s, CPU reaches 100%, p95 latency climbs, and an incident opens (**Awaiting approval**).
5. Open the incident. Show the **root cause**, the **cited evidence** (real metrics and log lines), the **confidence**, and the **AI output evaluation**.
6. In the **Recovery Centre**, click **Approve recovery**, then **Confirm & execute recovery**. The agent restarts *only* `sentinel-demo-app`.
7. Watch **Verify**: 5 healthy samples later the incident becomes **Recovered**, with real before/after metrics and a fresh PID.

Bonus, the failed-recovery story: inject **Bad config push**, then approve **Restart demo container** (the
alternative) instead of the recommended rollback. Verification **fails honestly**, Sentinel re-investigates, sees the
failed attempt, and recommends **rollback_config**. Approve it to recover.

Headless check of all scenarios:

```bash
.venv/bin/python scripts/demo_flow.py cpu_hog
.venv/bin/python scripts/demo_flow.py latency_spike
.venv/bin/python scripts/demo_flow.py bad_config --first-action restart_container
```

## Deployment

Beginner-friendly step-by-step guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Summary:

- **Backend → Render**: *New → Blueprint →* select this repo (uses `render.yaml`). Set `OPERATOR_API_KEY`,
  `AGENT_TOKEN`, `GEMINI_API_KEY`, and `CORS_ORIGINS` in the dashboard. Verify with `curl https://<app>.onrender.com/health`.
- **Frontend → Vercel**: import the repo with **Root Directory = `frontend`** and set `NEXT_PUBLIC_API_URL=https://<app>.onrender.com`.
- **Agent → your laptop**: in `.env`, set `SENTINEL_API_URL=https://<app>.onrender.com` and the same `AGENT_TOKEN`, then run `.venv/bin/python agent/main.py`.
  Or run agent + demo app in one container anywhere with `Dockerfile.agent` (see the deployment guide).
- **History**: optional `DATABASE_URL` (PostgreSQL) keeps incidents across Render restarts.

The cloud backend never touches Docker. The agent connects outbound and runs only approved, allowlisted jobs.

## Testing

```bash
cd backend && ../.venv/bin/python -m pytest -q        # detection, auth, approval, recovery, verification, AI guardrails, known-root-cause evaluation, agent allowlist
cd frontend && npx eslint . && npx tsc --noEmit && npm run build
```

Details: [docs/TESTING.md](docs/TESTING.md). API reference: [docs/API.md](docs/API.md) (live OpenAPI at `/docs`).

## Disclosure of third-party components

FastAPI, Uvicorn, Pydantic, SQLAlchemy, httpx, psutil, prometheus-client, python-dotenv, Docker SDK for Python,
Prometheus, Next.js, React, Tailwind CSS, Recharts, Lucide icons, the Manrope, Inter, Space Grotesk and JetBrains Mono
fonts, and the Google Gemini API.
Built with the help of AI coding tools (Claude Code), as the event rules permit.

## Honest limitations

- Render's free tier sleeps after 15 min idle (~50 s cold start) and its disk is ephemeral, so SQLite history resets on redeploy. Set `DATABASE_URL` to a PostgreSQL database to keep it (see docs/DEPLOYMENT.md).
- One monitored service and two recovery actions, on purpose: the allowlist is the safety model.
- Failure scenarios are injected deliberately, and the dashboard labels them as demo controls.
