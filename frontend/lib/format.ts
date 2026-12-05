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
  monitor_only: "Monitor only",
  manual_investigation: "Escalate to engineer",
  inject_failure: "Inject controlled failure",
};

export const SCENARIOS: { id: string; label: string; detail: string }[] = [
  { id: "cpu_hog", label: "CPU exhaustion", detail: "Runaway batch job saturates CPU; API latency rises" },
  { id: "memory_leak", label: "Memory leak", detail: "Unbounded cache grows toward the memory limit" },
  { id: "error_storm", label: "Upstream failures", detail: "Payment dependency times out; HTTP 5xx spike" },
  { id: "crash", label: "Process crash", detail: "Worker crashes; service stops answering" },
  { id: "bad_config", label: "Bad config push", detail: "Persisted invalid config; restart alone won't fix it" },
];
