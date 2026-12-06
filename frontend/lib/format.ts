import type { Scenario } from "./types";

export const pct = (v: number | null | undefined, digits = 1) => (v == null ? "—" : `${v.toFixed(digits)}%`);
export const ratio = (v: number | null | undefined, digits = 1) => (v == null ? "—" : `${(v * 100).toFixed(digits)}%`);
export const ms = (v: number | null | undefined) =>
  v == null ? "—" : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`;
export const mb = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v)} MB`);

export function duration(s: number | null | undefined) {
  if (s == null) return "—";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${Math.round(s % 60)}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export function ago(iso: string | null | undefined, now = Date.now()) {
  if (!iso) return "—";
  const s = Math.max(0, (now - new Date(iso).getTime()) / 1000);
  if (s < 5) return "just now";
  if (s < 60) return `${Math.round(s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return new Date(iso).toLocaleDateString();
}

export const clock = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";

export const stamp = (iso: string | null | undefined) =>
  iso
    ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" })
    : "—";

export const humanize = (s: string | null | undefined) => (s ? s.replace(/_/g, " ") : "—");

export const ACTION_LABEL: Record<string, string> = {
  restart_container: "Restart demo container",
  rollback_config: "Roll back config + restart",
  rollback_deployment: "Roll back release + restart",
  deploy_version: "Deploy release (demo control)",
  monitor_only: "Monitor only",
  manual_investigation: "Escalate to engineer",
  inject_failure: "Inject controlled failure",
};

export interface ScenarioInfo {
  id: Scenario;
  label: string;
  detail: string;
  /** what CODE HIRA is expected to detect, shown before the operator injects the fault */
  expect: string;
  /** the four blueprint simulations come first; the others are advanced stories */
  core: boolean;
  /** stops the service outright: the Lab asks for an explicit confirmation */
  disruptive?: boolean;
}

export const SCENARIOS: ScenarioInfo[] = [
  { id: "cpu_hog", label: "Inject CPU load", core: true,
    detail: "A runaway batch job starts 4 busy workers inside the test app.",
    expect: "CPU over threshold within ~6–10 s, then p95 latency rises." },
  { id: "memory_leak", label: "Inject memory pressure", core: true,
    detail: "A session cache with no eviction grows towards the memory budget.",
    expect: "Memory climbs steadily; the app's own health check reports cache pressure." },
  { id: "gradual_leak", label: "Slow memory drift", core: false,
    detail: "Session entries stop expiring, so memory grows by about 4% of the budget per minute.",
    expect: "No alert at first; after a few minutes the Predict page shows a rising trend and an estimated time to the memory threshold. About 15 min later the threshold is crossed and an incident opens." },
  { id: "latency_spike", label: "Introduce API latency", core: true,
    detail: "Leaked DB connections exhaust the pool; every order waits 0.6–1.1 s.",
    expect: "p95 latency over threshold while CPU and memory stay normal." },
  { id: "crash", label: "Stop test application", core: true, disruptive: true,
    detail: "The worker process exits. The service stops answering entirely.",
    expect: "Health checks fail and availability drops to 0%; critical incident." },
  { id: "error_storm", label: "Upstream failures", core: false,
    detail: "The payments dependency times out; about half of orders return HTTP 5xx.",
    expect: "Error rate over threshold, with upstream timeouts in the logs." },
  { id: "bad_config", label: "Bad config push", core: false,
    detail: "An invalid config is persisted to disk, so a restart alone will not fix it.",
    expect: "5xx errors; a plain restart fails verification and CODE HIRA escalates to rollback." },
];
