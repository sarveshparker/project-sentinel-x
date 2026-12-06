"use client";

import { Activity, Box, Cpu, Gauge, HeartPulse, MemoryStick, ScrollText, Server, Timer } from "lucide-react";
import dynamic from "next/dynamic";
import { type ReactNode, useState } from "react";
import { Card, cx, Empty, ErrorNote, PageHeader, Skeleton, StatusBadge } from "@/components/ui";
import { useMetricHistory } from "@/hooks/useMetricHistory";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ago, clock, duration, mb, ms, pct, ratio } from "@/lib/format";
import type { HistoryPoint } from "@/lib/types";

const MetricChart = dynamic(() => import("@/components/MetricChart").then((m) => m.MetricChart), {
  ssr: false,
  loading: () => <Skeleton className="h-[220px]" />,
});

const WINDOWS = [10, 30, 60] as const;

export default function LiveMonitoringPage() {
  const [minutes, setMinutes] = useState<(typeof WINDOWS)[number]>(10);
  const m = useSharedPoll("metrics", api.metrics, 2000);
  const h = useMetricHistory(minutes, 3000);
  const svc = useSharedPoll("services", api.services, 2500);
  const logs = useSharedPoll("logs:60", () => api.logs(60), 3000);

  const snap = m.data;
  const s = snap?.target.sample;
  const th = snap?.thresholds;
  const points = h.data?.points ?? [];

  const charts = [
    { k: "cpu_percent" as const, l: "CPU utilisation", unit: "% of available CPU", icon: Cpu, t: th?.cpu_percent, f: (v: number) => `${Math.round(v)}%`, max: 100, now: pct(s?.cpu_percent) },
    { k: "memory_percent" as const, l: "Memory utilisation", unit: "% of memory budget", icon: MemoryStick, t: th?.memory_percent, f: (v: number) => `${Math.round(v)}%`, max: 100, now: `${pct(s?.memory_percent)} · ${mb(s?.memory_mb)}` },
    { k: "latency_p95_ms" as const, l: "API response time (p95)", unit: "milliseconds", icon: Timer, t: th?.latency_p95_ms, f: (v: number) => ms(v),
      a: (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`), now: `${ms(s?.latency_p95_ms)} · p50 ${ms(s?.latency_p50_ms)}` },
    { k: "error_rate" as const, l: "HTTP error rate", unit: "% of requests returning 5xx", icon: Gauge, t: th?.error_rate, f: (v: number) => `${Math.round(v * 100)}%`, max: 1, now: ratio(s?.error_rate) },
  ];

  return (
    <>
      <PageHeader
        n={2}
        title="Live Monitoring"
        subtitle="Real measurements from the monitored test application, sampled every 2 seconds. Dashed marigold lines are the detection thresholds."
        actions={
          <div className="flex rounded-md border border-line bg-panel p-0.5" role="tablist" aria-label="Time window">
            {WINDOWS.map((w) => (
              <button key={w} role="tab" aria-selected={minutes === w} onClick={() => setMinutes(w)}
                className={cx("rounded px-3 py-1.5 text-[12.5px] font-semibold", minutes === w ? "bg-accent text-white" : "text-ink-2 hover:text-ink")}>
                Last {w} min
              </button>
            ))}
          </div>
        }
      />
      {m.error && <div className="mb-6"><ErrorNote>{m.error}</ErrorNote></div>}

      {/* Service availability and container status */}
      <section aria-label="Service status" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatusTile icon={HeartPulse} label="Health check" value={s ? <StatusBadge status={s.health === "healthy" ? "healthy" : s.health} /> : "—"}
          sub={s?.health_detail?.length ? s.health_detail.join("; ") : "GET /health returns 200"} />
        <StatusTile icon={Activity} label="Availability (10 min)" value={<span className="metric text-[26px] font-semibold">{ratio(snap?.target.availability_10m, 2)}</span>}
          sub="share of synthetic requests that succeeded" />
        <StatusTile icon={Box} label="Container status"
          value={s ? <StatusBadge status={s.container_status === "running" ? "running" : s.container_status ?? "unknown"} /> : "—"}
          sub={`${snap?.agent.executor ? `executor: ${snap.agent.executor}` : "executor unknown"} · restarts ${s?.restart_count ?? "—"}`} />
        <StatusTile icon={Server} label="Process" value={<span className="metric text-[26px] font-semibold">{duration(s?.uptime_s)}</span>}
          sub={`uptime · pid ${s?.pid ?? "—"} · sample ${s?.age_s != null ? `${Math.round(s.age_s)}s old` : "—"}`} />
      </section>

      <Card title={`Availability · last ${minutes} min`} icon={HeartPulse} className="mt-6" action={<span>one bar per sample · emerald healthy · marigold degraded · crimson down</span>}>
        <HealthStrip points={points} />
      </Card>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        {charts.map((c) => (
          <Card key={c.k} title={c.l} icon={c.icon} action={<span className="font-mono text-ink">now {c.now}</span>}>
            {points.length ? (
              <MetricChart points={points} metric={c.k} label={c.l} threshold={c.t} format={c.f} axisFormat={"a" in c ? c.a : undefined} domainMax={"max" in c ? c.max : undefined} height={220} />
            ) : h.loading ? <Skeleton className="h-[220px]" /> : <Empty title="No samples yet">Start the recovery agent to stream telemetry.</Empty>}
            <p className="mt-2 text-[11px] text-muted">Y axis: {c.unit} · X axis: local time · threshold {c.t == null ? "—" : c.f(c.t)}</p>
          </Card>
        ))}
      </div>

      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <Card title="Service inventory" icon={Server}>
          {svc.error && <ErrorNote>{svc.error}</ErrorNote>}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <caption className="sr-only">Monitored services with health, resource usage and last health check</caption>
              <thead className="text-left">
                <tr className="border-b border-line">
                  {["Service", "Health", "CPU", "Memory", "p95", "Errors", "Avail.", "Uptime", "Checked"].map((x) => (
                    <th key={x} scope="col" className="mono-label px-2 py-2 text-muted">{x}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {svc.loading && !svc.data && <tr><td colSpan={9}><Skeleton className="my-2 h-20" /></td></tr>}
                {svc.data?.services.map((x) => (
                  <tr key={x.name} className="border-b border-line/70 align-top last:border-0">
                    <td className="px-2 py-3">
                      <div className="font-semibold text-ink">{x.name}</div>
                      <div className="text-xs text-muted">{x.kind}{x.container ? ` · ${x.container}` : ""}{x.container_status ? ` · ${x.container_status}` : ""}</div>
                      <div className="mt-1 max-w-xs text-xs text-ink-2">{x.detail}</div>
                    </td>
                    <td className="px-2 py-3"><StatusBadge status={x.status} /></td>
                    <td className="metric px-2 py-3">{pct(x.cpu_percent)}</td>
                    <td className="metric px-2 py-3">{mb(x.memory_mb)}</td>
                    <td className="metric px-2 py-3">{ms(x.latency_p95_ms)}</td>
                    <td className="metric px-2 py-3">{ratio(x.error_rate)}</td>
                    <td className="metric px-2 py-3">{ratio(x.availability, 2)}</td>
                    <td className="metric px-2 py-3">{duration(x.uptime_s)}</td>
                    <td className="px-2 py-3 text-xs text-muted">{ago(x.last_check)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs text-muted">A dash (—) means the metric does not apply or has not been measured. CODE HIRA never fills gaps with made-up values.</p>
        </Card>

        <Card title={`Application logs · ${logs.data?.service ?? "test app"}`} icon={ScrollText} action={<span>latest {logs.data?.lines.length ?? 0} lines</span>}>
          {!logs.data?.lines.length ? <Empty title="No log lines yet" /> : (
            <ol className="max-h-[460px] overflow-y-auto rounded-md border border-line bg-[#fbf7ee] p-3 font-mono text-[11.5px] leading-relaxed">
              {[...logs.data.lines].reverse().map((l, i) => {
                const lvl = /\b(CRITICAL|ERROR)\b/.test(l.line) ? "crit" : /\bWARNING\b/.test(l.line) ? "warn" : "info";
                return (
                  <li key={`${l.ts}-${i}`} className={cx("whitespace-pre-wrap break-words border-l-2 py-0.5 pl-2",
                    lvl === "crit" ? "border-crit text-crit" : lvl === "warn" ? "border-marigold text-ink" : "border-transparent text-ink-2")}>
                    <span className="text-muted">{clock(l.ts)} </span>{l.line}
                  </li>
                );
              })}
            </ol>
          )}
        </Card>
      </div>
    </>
  );
}

function StatusTile({ icon: Icon, label, value, sub }: { icon: typeof Activity; label: string; value: ReactNode; sub: string }) {
  return (
    <div className="rounded-lg border border-line bg-panel px-4 py-3.5">
      <div className="mono-label flex items-center gap-1.5 text-muted"><Icon className="size-3.5" aria-hidden />{label}</div>
      <div className="mt-2 flex min-h-8 items-center">{value}</div>
      <div className="mt-1 truncate text-xs text-muted" title={sub}>{sub}</div>
    </div>
  );
}

/** One bar per sample, coloured by the health the probe reported. Gaps (no sample) stay empty. */
function HealthStrip({ points }: { points: HistoryPoint[] }) {
  if (!points.length) return <Empty title="No samples yet" />;
  const healthy = points.filter((p) => p.health === "healthy").length;
  const step = Math.max(1, Math.ceil(points.length / 180));
  const bars = points.filter((_, i) => i % step === 0);
  return (
    <figure aria-label={`${healthy} of ${points.length} samples healthy`}>
      <div className="flex h-10 items-stretch gap-px" role="img" aria-hidden>
        {bars.map((p) => (
          <span key={p.ts} title={`${clock(p.ts)} · ${p.health ?? "no data"}`}
            className={cx("min-w-px flex-1 rounded-[1px]",
              p.health === "healthy" ? "bg-ok/80" : p.health === "degraded" ? "bg-marigold" : p.health === "down" ? "bg-crit" : "bg-line")} />
        ))}
      </div>
      <figcaption className="mt-2 flex justify-between text-[11px] text-muted">
        <span>{clock(points[0].ts)}</span>
        <span className="font-semibold text-ink-2">{((healthy / points.length) * 100).toFixed(1)}% of samples healthy</span>
        <span>{clock(points.at(-1)?.ts)}</span>
      </figcaption>
    </figure>
  );
}
