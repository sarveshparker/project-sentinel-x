# CLAUDE.md: guidance for AI coding sessions on Sentinel X

Read `ARCHITECTURE.md` first. Rules that keep the demo safe and honest:

- **Never** add an endpoint, action or agent code path that runs shell commands, `docker exec`, or accepts a
  container name or command from the network. New recovery actions must be added to BOTH
  `backend/app/ai/schema.py::EXECUTABLE_ACTIONS` and `agent/main.py::ALLOWED_ACTIONS`, with tests.
- **Never** mark an incident `recovered` without `recovery/service.py::verification_step` passing.
- **Never** show invented numbers in the UI. Missing data renders as "—".
- Secrets come only from env vars (`.env` is git-ignored). Don't print them, and don't put them in URLs.
- Label fallback and demo behaviour visibly (`rule-based`, `executor=process`, "demo control").

## Commands

```bash
.venv/bin/uvicorn app.main:app --app-dir backend --port 8000   # backend
.venv/bin/python agent/main.py                                  # agent (Docker if available, else process mode)
cd frontend && npm run dev                                      # UI
cd backend && ../.venv/bin/python -m pytest -q                  # tests — run after every backend change
cd frontend && npx eslint . && npx tsc --noEmit                 # UI checks
.venv/bin/python scripts/demo_flow.py cpu_hog                   # end-to-end loop
```

The frontend is **Next.js 16 with Cache Components**. Read `frontend/node_modules/next/dist/docs/` before changing
routing or data fetching. `usePathname`/`useSearchParams`/`useParams` must sit inside `<Suspense>`.
