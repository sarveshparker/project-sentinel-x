# Deployment guide (beginner-friendly)

Target: **backend on Render**, **frontend on Vercel**, **agent + demo app on the presenter's laptop**.
Do not call deployment "done" until every check in step 4 passes against the public URLs.

## 0. Push the repo to GitHub

```bash
git remote add origin https://github.com/<you>/project-sentinel-x.git
git push -u origin main
```

Check on GitHub that **no `.env` file** is in the repo.

## 1. Backend → Render

1. Sign in to https://render.com → **New → Blueprint** → pick the repo. Render reads `render.yaml`.
2. When it asks for the `sync: false` variables, enter:
   - `OPERATOR_API_KEY`: a new random value (`python3 -c "import secrets;print(secrets.token_urlsafe(32))"`)
   - `AGENT_TOKEN`: another new random value
   - `GEMINI_API_KEY`: from https://aistudio.google.com/apikey (optional)
   - `CORS_ORIGINS`: leave as `http://localhost:3000` for now (you update it after step 2)
3. Wait for **Live**. Note the URL, e.g. `https://sentinel-x-backend-mw7y.onrender.com`.
4. Test it: `curl https://sentinel-x-backend-mw7y.onrender.com/health` → `{"status":"ok",…}`

## 2. Frontend → Vercel

1. https://vercel.com → **Add New → Project** → import the repo.
2. **Root Directory: `frontend`** (important). The framework is detected as Next.js.
3. Environment variable: `NEXT_PUBLIC_API_URL = https://sentinel-x-backend-mw7y.onrender.com` (no trailing slash).
4. Deploy. Note the URL, e.g. `https://sentinel-x.vercel.app`.
5. Back in Render, set `CORS_ORIGINS = https://sentinel-x.vercel.app` → **Save** (it redeploys).

## 3. Agent → laptop, connected to the cloud

In the repo-root `.env` on the laptop:

```
SENTINEL_API_URL=https://sentinel-x-backend-mw7y.onrender.com
AGENT_TOKEN=<the same value you set on Render>
CHAOS_TOKEN=<any random value>
```

```bash
docker compose up -d --build          # demo app + Prometheus
.venv/bin/python agent/main.py        # watch for "agent … → control plane https://…"
```

## 4. Verify (do not skip)

- [ ] `https://<render>/health` returns `ok`
- [ ] The Vercel dashboard header shows **Backend v1.0.0** and **Recovery agent online**
- [ ] Settings → AI integration shows **configured** (or *fallback only* if you skipped the key)
- [ ] Sign in with the Render `OPERATOR_API_KEY`, then run the CPU-exhaustion demo end to end from the Vercel URL
- [ ] Browser devtools → Network: no CORS errors

## Troubleshooting

| Symptom | Fix |
|---|---|
| Dashboard says *Cannot reach the Sentinel backend* | Check `NEXT_PUBLIC_API_URL` on Vercel and **redeploy** (it is baked in at build time). Render may be cold-starting: wait ~50 s |
| CORS error in the console | `CORS_ORIGINS` on Render must exactly equal the Vercel origin (scheme + host, no trailing slash) |
| Agent logs `401` | `AGENT_TOKEN` differs between laptop `.env` and Render |
| Agent says *falling back to PROCESS executor* | Docker Desktop is not running, or `docker compose up` was not run |
| Incident history disappeared | Render free tier has an ephemeral disk. Expected after a redeploy or sleep |

Before presenting: open the Vercel URL **2 minutes early** so Render wakes up, and keep the agent running.
