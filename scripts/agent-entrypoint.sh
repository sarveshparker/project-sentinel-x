#!/bin/sh
# Container entrypoint for Dockerfile.agent. Checks the required settings, then runs the agent, which starts and
# supervises the demo app as a child process (EXECUTOR=process).
set -eu

if [ -z "${SENTINEL_API_URL:-}" ] || [ -z "${AGENT_TOKEN:-}" ]; then
  echo "agent-entrypoint: SENTINEL_API_URL and AGENT_TOKEN must be set" >&2
  exit 64
fi

# The chaos token only travels between the agent and its own child demo app inside this container, so a random
# per-start value is enough when none is supplied.
if [ -z "${CHAOS_TOKEN:-}" ]; then
  CHAOS_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
  export CHAOS_TOKEN
fi

exec python /app/agent/main.py
