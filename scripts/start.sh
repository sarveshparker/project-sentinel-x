#!/usr/bin/env bash
# One command to set up and run the whole Sentinel X stack locally:
#
#     ./scripts/start.sh
#
# 1. Creates/fills .env with random secrets (scripts/init_env.py; never overwrites, never prints them)
# 2. Creates the Python venv and installs backend + agent dependencies (only when requirements change)
# 3. Installs frontend dependencies (only when package-lock.json changes)
# 4. Starts the control plane, the recovery agent (which runs the demo app) and the command center,
#    each on a free port, and copies the operator key to the clipboard for "Operator sign-in"
# Ctrl+C stops everything. Logs: .logs/
#
# Optional overrides: BACKEND_PORT (8000), FRONTEND_PORT (3000), DEMO_PORT (8001); busy ports are skipped.
# NO_OPEN=1 skips opening the browser, NO_CLIPBOARD=1 skips copying the operator key.
# Docker is used for the demo app + Prometheus only if Docker is running (otherwise process mode, clearly labelled).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
LOGS="$ROOT/.logs"
mkdir -p "$LOGS"
say() { printf '\033[1;36m▸\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; exit 1; }

port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
TAKEN=" "
free_port() {  # first free port at or after $1 that this script has not already handed out; sets PORT
  PORT=$1
  while port_busy "$PORT" || [[ "$TAKEN" == *" $PORT "* ]]; do PORT=$((PORT + 1)); done
  TAKEN="$TAKEN$PORT "
}

# --- 0. tools ------------------------------------------------------------------------------------------------
PY=""
for cand in python3.14 python3.13 python3.12 python3; do
  if command -v "$cand" >/dev/null && "$cand" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
    PY=$(command -v "$cand"); break
  fi
done
[ -n "$PY" ] || die "Python 3.12+ is required (https://www.python.org/downloads/)"
command -v npm >/dev/null || die "Node.js 20+ is required (https://nodejs.org/)"

# --- 1. secrets ----------------------------------------------------------------------------------------------
say "Secrets"
"$PY" scripts/init_env.py | sed 's/^/  /'

# --- 2. python dependencies ----------------------------------------------------------------------------------
STAMP=.venv/.sentinel-deps
if [ ! -x .venv/bin/python ]; then
  say "Creating Python virtualenv (.venv)"
  "$PY" -m venv .venv
fi
if [ ! -f "$STAMP" ] || [ backend/requirements.txt -nt "$STAMP" ] || [ agent/requirements.txt -nt "$STAMP" ]; then
  say "Installing backend + agent dependencies"
  .venv/bin/pip install -q --disable-pip-version-check -r backend/requirements.txt -r agent/requirements.txt
  touch "$STAMP"
fi

# --- 3. frontend dependencies --------------------------------------------------------------------------------
if [ ! -f frontend/node_modules/.package-lock.json ] || [ frontend/package-lock.json -nt frontend/node_modules/.package-lock.json ]; then
  say "Installing frontend dependencies"
  (cd frontend && npm install --no-audit --no-fund --loglevel=error)
fi

# --- 4. ports + per-run environment (exported values win over .env, which is never rewritten here) -----------
free_port "${BACKEND_PORT:-8000}"; BACKEND_PORT=$PORT
free_port "${DEMO_PORT:-8001}"; DEMO_PORT=$PORT
free_port "${FRONTEND_PORT:-3000}"; FRONTEND_PORT=$PORT

existing_cors=$(grep -E '^CORS_ORIGINS=' .env | tail -1 | cut -d= -f2- || true)
export CORS_ORIGINS="${existing_cors:+$existing_cors,}http://localhost:$FRONTEND_PORT,http://127.0.0.1:$FRONTEND_PORT"
export SENTINEL_API_URL="http://127.0.0.1:$BACKEND_PORT"
export NEXT_PUBLIC_API_URL="http://localhost:$BACKEND_PORT"
export DEMO_APP_URL="http://127.0.0.1:$DEMO_PORT"

if docker info >/dev/null 2>&1 && [ "$DEMO_PORT" = 8001 ]; then
  say "Docker is running: starting demo app + Prometheus containers"
  docker compose up -d --build >"$LOGS/docker.log" 2>&1 || die "docker compose failed (see .logs/docker.log)"
  export EXECUTOR=docker PROMETHEUS_URL="http://127.0.0.1:9090"
else
  export EXECUTOR=process PROMETHEUS_URL=""
fi

# --- 5. start everything -------------------------------------------------------------------------------------
# Job control: each component gets its own process group, so stopping it also stops its children
# (Next.js workers, the demo app the agent supervises).
set -m
PIDS=()
cleanup() {
  trap - INT TERM EXIT
  echo
  say "Stopping Sentinel X"
  for pid in ${PIDS[@]+"${PIDS[@]}"}; do kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap 'cleanup; exit 0' INT TERM   # Ctrl+C: stop everything and exit cleanly
trap cleanup EXIT

say "Starting control plane on :$BACKEND_PORT"
.venv/bin/python -m uvicorn app.main:app --app-dir backend --port "$BACKEND_PORT" >"$LOGS/backend.log" 2>&1 &
PIDS+=($!)
for _ in $(seq 1 60); do
  curl -sf "http://127.0.0.1:$BACKEND_PORT/health" >/dev/null && break
  kill -0 "${PIDS[0]}" 2>/dev/null || die "control plane exited (see .logs/backend.log)"
  sleep 0.5
done
curl -sf "http://127.0.0.1:$BACKEND_PORT/health" >/dev/null || die "control plane did not become healthy (see .logs/backend.log)"

say "Starting recovery agent ($EXECUTOR mode, demo app on :$DEMO_PORT)"
.venv/bin/python agent/main.py >"$LOGS/agent.log" 2>&1 &
PIDS+=($!)

say "Starting command center on :$FRONTEND_PORT"
(cd frontend && exec npx next dev --port "$FRONTEND_PORT") >"$LOGS/frontend.log" 2>&1 &
PIDS+=($!)
for _ in $(seq 1 120); do
  curl -sf -o /dev/null "http://localhost:$FRONTEND_PORT" && break
  kill -0 "${PIDS[2]}" 2>/dev/null || die "command center exited (see .logs/frontend.log)"
  sleep 0.5
done

clip=""
if command -v pbcopy >/dev/null && [ -z "${NO_CLIPBOARD:-}" ]; then
  grep -E '^OPERATOR_API_KEY=' .env | tail -1 | cut -d= -f2- | tr -d '\n' | pbcopy && clip=" (copied to your clipboard)"
fi

cat <<EOF

  Sentinel X is running
  ─────────────────────────────────────────────────────────────
  Command center   http://localhost:$FRONTEND_PORT
  Control plane    http://localhost:$BACKEND_PORT/health
  Demo app         $DEMO_APP_URL   (executor: $EXECUTOR)
  Operator key     OPERATOR_API_KEY in .env$clip
  Logs             .logs/backend.log · agent.log · frontend.log
  ─────────────────────────────────────────────────────────────
  Press Ctrl+C to stop everything.

EOF

if command -v open >/dev/null && [ -z "${NO_OPEN:-}" ]; then open "http://localhost:$FRONTEND_PORT"; fi

# Stop everything if any of the three exits on its own.
while :; do
  for pid in ${PIDS[@]+"${PIDS[@]}"}; do
    kill -0 "$pid" 2>/dev/null || die "a component exited; see .logs/ (stopping the rest)"
  done
  sleep 2
done
