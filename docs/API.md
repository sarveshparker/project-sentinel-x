# Sentinel X — API reference

Base URL: `http://localhost:8000` locally, or your Render URL. Interactive OpenAPI docs: **`/docs`** (disabled when `ENVIRONMENT=production`). Every response carries `nosniff`, HSTS and `X-Frame-Options: DENY`; `/api/*` responses are `Cache-Control: no-store`. Operator-key checks are rate limited per IP: 10/min on `/api/auth/verify` and 10 failed keys/min on any operator endpoint (429 with `Retry-After`).

Auth:
- **Public** (read-only): no headers.
- **Operator**: header `X-Operator-Key: <OPERATOR_API_KEY>`. Missing or wrong → `401`; key not configured on server → `503`.
- **Agent**: header `Authorization: Bearer <AGENT_TOKEN>`.

Errors are JSON: `{"detail": "<message>"}`.

## Required endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/health` | public | Control-plane liveness: `{status, version, environment, uptime_s, agent_online, time}` |
| GET | `/api/metrics` | public | Snapshot: `overall` status, `target` (latest sample + status + 10-min availability), `control_plane`, `agent`, `thresholds`, `incidents` counts + avg recovery time |
| GET | `/api/services` | public | Service inventory: demo app, control plane, agent, Prometheus. Status, CPU, memory, p95, error rate, availability, uptime, last check |
| GET | `/api/incidents?status=all\|active\|resolved&limit=50` | public | Incident summaries, newest first |
| GET | `/api/incidents/{id}` | public | Full incident: `diagnosis`, `diagnoses[]`, `evidence[]`, `approvals[]`, `operations[]`, `verifications[]` |
| GET | `/api/incidents/{id}/timeline` | public | Ordered timeline events `{ts, kind, actor, message, data}` |
| POST | `/api/demo/inject-failure` | operator | Body `{"scenario": "cpu_hog"\|"memory_leak"\|"gradual_leak"\|"latency_spike"\|"error_storm"\|"crash"\|"bad_config"}` (`gradual_leak`: memory grows ~4 % of the budget per minute, for demonstrating early warning) → `202 {operation_id}`. Queued for the local agent |
| POST | `/api/incidents/{id}/investigate` | operator | Re-runs the AI investigation → `202`. `409` if one is already running, recovery is in progress, or the incident is already `recovered`/`auto_resolved`. A new diagnosis invalidates earlier unused approvals |
| POST | `/api/incidents/{id}/approve` | operator | Body `{"action": "restart_container", "operator": "Name", "comment": "…"}` → `{approval_id, expires_at}`. `400` if not allowlisted or not proposed. `409` if the incident is not awaiting approval |
| POST | `/api/incidents/{id}/recover` | operator | Body `{"approval_id": 1}` (optional) → `202 {operation}`. `403` without a valid unused approval, or if the approval was given for an older diagnosis. `409` if already in progress |

## Additional endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/incidents/{id}/reject` | operator | `{"operator", "reason"}`. Records a rejection |
| GET | `/api/metrics/history?service=&minutes=10&since=` | public | Time series for charts (≤300 points). Optional `since` (ISO time) returns only newer points, for incremental polling |
| GET | `/api/events?limit=30` | public | Recent events across all incidents |
| GET | `/api/logs?limit=100` | public | Recent demo-app log lines |
| GET | `/api/recovery/operations` | public | Operation history |
| GET | `/api/audit` | operator | Security audit log (client IPs masked, e.g. `ip:203.0.113.x`) |
| GET | `/api/status` | public | Backend, AI (model chain, last error, counts), agent and security configuration |
| GET | `/api/settings` | public | Thresholds, monitoring config, allowlist, timeouts (no secrets) |
| PUT | `/api/settings/thresholds` | operator | Partial update of thresholds (validated ranges) |
| POST | `/api/auth/verify` | operator | `200` if the key is valid (used by the sign-in dialog) |

## Advanced intelligence (FIXORA upgrade)

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/impact` | public | Dependency map: nodes with live health (`healthy`/`degraded`/`down`/`unknown`), edges with the code that creates each one, origin/symptom analysis, recovery order and the scoring weights |
| GET | `/api/copilot/status` | public | Whether Claude is configured (never the key), model, today's AI-answer budget, suggested questions |
| POST | `/api/copilot/ask` | public, 8/min per IP | `{"question" (1–500 chars), "conversation_id"?}`. Answers from read-only tools with citations `[C1]`; Claude when `ANTHROPIC_API_KEY` is set, otherwise deterministic. Returns `{conversation_id, message}`; `message` lists `citations`, `tools` used, `engine`, `fallback_reason` and `guardrails`. `429` over the limit |
| GET | `/api/copilot/conversations/{id}` | public | A stored conversation (the id is a random 32-hex token held by the browser; kept 7 days) |
| GET | `/api/impact/{node_id}` | public | One component: upstream, downstream, blast radius if it failed (a what-if, even when healthy) and the evidence for its connections. `404` for an unknown id |
| GET | `/api/deployments?limit=20` | public | Running release (as the app reports it, `null` when unknown), `last_known_good`, `rollback_target` (or `rollback_unavailable_reason`), the operation in flight, the active incident, the regression-check rules, and deployment history with each before/after `comparison` |
| GET | `/api/priority?scope=active\|all&limit=20` | public | Incidents ranked by a reproducible score (0–100, classes P1–P4). Each row has `score`, `class`, `factors` (points, max, reason), `reasons`, `facts` (the inputs, so the score can be recomputed), `affected_services`, `investigation_order` (likely origins before symptoms, active incidents only) and `recommended_response`. The weights and class thresholds are returned with the result |
| GET | `/api/predictions?window=15\|60\|360\|1440` | public | Kept apart: `confirmed_incidents` (active), `anomalies` (samples over a threshold or failing health checks in the last 5 min) and `predicted_risks` (significant rising trends). Per service: `risk` (score 0–100, level, factors with reasons), per metric `state` (`rising`/`falling`/`stable`/`above_threshold`/`insufficient_data`), the least-squares `fit` (slope per min, R², n, t), `eta` (time to threshold with a range, only when defensible, else `eta_note` says why), chart `points`, `line` and `projection`; `recurrence` (incidents in 7 days); recent `early_warnings`; the `method` and its caveats. 15 min reads raw samples, longer windows the per-minute roll-ups. Read-only; `422` for other windows |
| GET | `/api/incidents/{id}/replay` | public | The incident reconstructed from records only: 11 `stages` (normal state, metric changes, detection, created, investigation, root cause, recommendation, approval, execution, verification, final), each `recorded`, `not_reached`, `not_applicable` or `unavailable` with its real timestamp and summary; `durations`; `metrics` (worst value per bucket, 5 min before detection to 1 min after close, with its `source`); `before_after` (from the verification); `relationships` (demo controls up to 3 min before detection, deployments, previous/next incident on the service); merged `events`. `404` unknown id |
| GET | `/api/knowledge` | public | Failure `patterns` per category (count, last 7 days, `repeated`, typical signal sets, per action how often verification passed or failed, median time to verified recovery), `totals`, the runbook list and `runbook_version`, and the `method` |
| GET | `/api/knowledge/search?q=&limit=` | public | Keyword search over stored incidents (title, service, category, root cause, diagnosis summary, signals, actions, verification results) and the runbooks; each hit has `score` and the `matched` words. `INC-0005` matches that incident exactly. `422` for an empty or over-200-character `q` |
| GET | `/api/knowledge/similar/{id}` | public | The most `similar` incidents (score 0–100 with its four factors), the `runbook` for this incident's category, and `suggestions`: past verified actions plus runbook actions, each with `state` (`eligible`, `caution`, `blocked`, `manual`, `not_needed`) and the `checks` behind it. Never creates an approval or job. `404` unknown id |
| GET | `/api/knowledge/runbooks`, `/api/knowledge/runbooks/{category}` | public | The versioned recovery procedures, one per failure category. `404` for an unknown category |
| GET | `/api/optimize?window=` | public | Read-only resource review over `window` minutes (60, 1440 or 10080; anything else is `422`). Per service: usage, the memory `allocation` and where it came from; `findings` (`overprovisioned_memory`, `excessive_usage`, `repeated_cpu_spikes`, `memory_released_by_restart`, `idle_demo_service`), each with evidence, a manual recommendation, `estimated_savings` and risks; `checks` that ran without a finding; `estimated` and `verified` totals kept apart; `pricing`; `method` |
| GET | `/api/incidents/{id}/replay/audit` | operator | Audit rows that reference this incident or its operations (approve, recover, dispatch, execute…). Rows whose actor is an IP address are never included |
| POST | `/api/deployments` | operator | **Demo control.** `{"version": "v1"\|"v2", "note"?}` queues `deploy_version` for the agent. `409` while any operation is in flight, while an incident is active on the service, when the running version is unknown, or when that version already runs. Audited |

The Copilot has no tool that changes state: approving, recovering and failure injection stay behind the operator key and the approval workflow above. Tool results are passed to Claude as labelled untrusted data; citations to data it did not read are removed, and any claim of having performed an action gets a correction appended.

Rolling back for an incident is not a deployments call: it is the recovery action `rollback_deployment`, approved and
executed through `/api/incidents/{id}/approve` and `/recover` like any other. `/recover` answers `409` (and keeps the
approval) when there is no rollback target, i.e. the running release was not put in place by a recorded deploy. The
incident is only `recovered` when verification also sees the app report the target release.

Predictions: a time-to-threshold is only returned when the rise is significant (|slope| ≥ 2 standard errors and a
minimum change), R² ≥ 0.6, there are at least 10 points and the crossing lies within the time span observed. The
monitor records an `early_warning` timeline event (never an incident) when such an estimate is under an hour away, at
most once per service and metric every 30 minutes. Per-minute roll-ups (`metric_rollups`, min/avg/max/p95) are kept 7
days. No accuracy figure is returned: it has not been measured.

Knowledge: only a recovery whose verification passed counts as a success. Suggestions are re-checked every time they
are read against the allowlist, the incident's status, the latest diagnosis (approval refuses actions it does not
propose), the rollback target, earlier failed attempts on the same incident, the failure category and release of the
past successes, and the agent. `eligible` means the approval workflow would accept the action now; it still needs an
operator's approval. Runbooks live in `backend/app/knowledge/runbooks.py` and contain no commands.

Optimize: read-only; it never changes an allocation, stops a service or writes to the database. Recommendations are
manual steps. Estimated savings are what a recommendation would free if applied and usage stayed the same; only memory
allocation recommendations count towards the estimated total. Verified savings are allocation decreases Sentinel has
actually observed in telemetry, followed by at least 60 minutes at the new size with no memory incident and a peak
under the memory threshold. The demo app's memory allocation is its reported budget; the control plane's is only known
if `CONTROL_PLANE_MEMORY_MB` is set. No CPU allocation is reported, so no CPU resize is estimated. Money appears only
when `OPTIMIZE_PRICE_PER_GB_MONTH` (and optionally `OPTIMIZE_CURRENCY`, default USD) is set.

Replay metrics: samples are deleted after `SAMPLE_RETENTION_MINUTES` (120). Before that happens, the monitor copies each
incident's window into `incident_metric_archive` (worst value per bucket, at most 300 points). Incidents from before
Phase 7 were never archived, so their replay says the samples are unavailable instead of drawing anything.

Impact health comes only from real signals: agent telemetry (the demo app's `GET /components`, measured over the last 30 s), a `SELECT 1` against the Sentinel database, and agent/Prometheus status. Anything without fresh data (older than 15 s) is `unknown`, never assumed healthy.

## Agent protocol

| Method | Path | Body / response |
|---|---|---|
| POST | `/api/agent/telemetry` | `{agent_id, executor: "docker"\|"process", prometheus_status, services: [ServiceTelemetry]}` → `{accepted, incidents_opened}` |
| POST | `/api/agent/jobs/claim?agent_id=` | → `{jobs: [{id, action, target, params, timeout_s}]}`. Marks them dispatched |
| POST | `/api/agent/jobs/{id}/result?agent_id=` | `{status: "succeeded"\|"failed", output, error}` → the operation. `409` if not dispatched |

`ServiceTelemetry`: `service, cpu_percent, memory_mb, memory_percent, latency_p50_ms, latency_p95_ms, error_rate (0–1),
request_rate, availability (0–1), health ("healthy"|"degraded"|"down"|"unknown"), health_detail[], container_status,
restart_count, uptime_s, pid, version ("v1"…, the release the app reports), prometheus{}, sources{}, logs[{ts, line}],
components[]`.

## Example: the whole loop with curl

```bash
K="X-Operator-Key: $OPERATOR_API_KEY"; J="content-type: application/json"
curl -X POST localhost:8000/api/demo/inject-failure -H "$K" -H "$J" -d '{"scenario":"cpu_hog"}'
curl localhost:8000/api/incidents?status=active            # wait for status awaiting_approval
curl -X POST localhost:8000/api/incidents/1/approve -H "$K" -H "$J" -d '{"action":"restart_container","operator":"Me"}'
curl -X POST localhost:8000/api/incidents/1/recover -H "$K" -H "$J" -d '{}'
curl localhost:8000/api/incidents/1 | python3 -m json.tool  # verifications[-1].status == "passed"
```
