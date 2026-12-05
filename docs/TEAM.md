# Team contribution guide

## Ownership

| Member | Owns | Main files | Can work independently because… |
|---|---|---|---|
| 1 · Frontend | Command center UI | `frontend/app/*`, `frontend/components/*` | All data comes through `frontend/lib/api.ts`, with types in `lib/types.ts`. The backend is live locally |
| 2 · Backend | API, DB, lifecycle, tests | `backend/app/api`, `incidents`, `database`, `recovery`, `tests` | Contract in `docs/API.md`. Run `pytest` after every change |
| 3 · AI engine | Prompting, schema, guardrails, fallback | `backend/app/ai/*` | One entry point: `investigator.investigate()`. Unit tests in `tests/test_ai.py` mock Gemini |
| 4 · DevOps | Demo app, agent, Docker, Prometheus, cloud | `demo-app/`, `agent/`, `docker-compose.yml`, `monitoring/`, `render.yaml` | Agent protocol in `docs/API.md`. `scripts/demo_flow.py` tests the whole loop |

## Interfaces (change these only together)

- **Telemetry sample** (agent → backend): `backend/app/schemas.py::ServiceTelemetry`
- **Diagnosis JSON** (AI → everything): `backend/app/ai/schema.py::Diagnosis`, mirrored in `frontend/lib/types.ts`
- **Job** (backend → agent): `{id, action, target, params, timeout_s}`. Allowed actions are listed in **both**
  `backend/app/ai/schema.py::EXECUTABLE_ACTIONS` and `agent/main.py::ALLOWED_ACTIONS`

## Workflow

1. `git checkout -b <member>/<feature>`
2. Small commits. Run the checks:
   - backend: `cd backend && ../.venv/bin/python -m pytest -q`
   - frontend: `cd frontend && npx eslint . && npx tsc --noEmit`
3. Open a PR to `main`. Someone else reviews it and runs `scripts/demo_flow.py cpu_hog` before merging.
4. Never commit `.env`. Never paste keys in chat or PRs.

## Integration checkpoints

| Hour | Checkpoint | Owner |
|---|---|---|
| 5 | Agent telemetry visible on Command Center charts | 4 + 1 |
| 12 | Gemini diagnosis visible with evidence + evaluation | 3 + 1 |
| 16 | Full UI demo: inject → approve → recovered | all |
| 21 | Same demo from the Vercel URL against Render | 4 |
| 23 | 3 clean rehearsals in a row, plus a screen-recorded backup | all |
