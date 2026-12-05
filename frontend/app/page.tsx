"use client";

import { Activity, AlertTriangle, CheckCircle2, Clock, Cpu, Gauge, MemoryStick, Radio, ShieldAlert, Timer } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { InjectFailure } from "@/components/InjectFailure";
import { Timeline } from "@/components/Timeline";
import { Card, cx, Empty, ErrorNote, IncidentStatusBadge, PageHeader, SeverityBadge, Skeleton, Stat, StatusBadge } from "@/components/ui";
import { useMetricHistory } from "@/hooks/useMetricHistory";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ago, duration, mb, ms, pct, ratio } from "@/lib/format";
import type { OverallStatus } from "@/lib/types";

// PERF-001: recharts is loaded after first paint; the placeholder has the chart's exact height (170px).
const MetricChart = dynamic(() => import("@/components/MetricChart").then((m) => m.MetricChart), {
  ssr: false,
  loading: () => <Skeleton className="h-[170px]" />,
});

const BANNER: Record<OverallStatus, { cls: string; icon: typeof Activity; title: string }> = {
  healthy: { cls: "border-ok/30 bg-ok/5 text-ok", icon: CheckCircle2, title: "All systems operational" },
  warning: { cls: "border-warn/30 bg-warn/5 text-warn", icon: AlertTriangle, title: "Anomalous behaviour observed" },
  degraded: { cls: "border-high/30 bg-high/5 text-high", icon: ShieldAlert, title: "Incident in progress" },
  critical: { cls: "border-crit/30 bg-crit/5 text-crit", icon: ShieldAlert, title: "Critical incident" },
  unknown: { cls: "border-idle/30 bg-idle/5 text-idle", icon: Radio, title: "No telemetry" },
};

export default function CommandCenter() {
  const m = useSharedPoll("metrics", api.metrics, 2000);
  const h = useMetricHistory(10, 3000);
  // Shared with the sidebar badge (same request); the dashboard lists the 10 most recent.
  const inc = useSharedPoll("incidents:active:20", () => api.incidents("active", 20), 2500);
  const activeList = inc.data?.incidents.slice(0, 10) ?? [];
  const ev = useSharedPoll("events:14", () => api.events(14), 3000);

  const snap = m.data;
  const s = snap?.target.sample;
  const th = snap?.thresholds;
  const over = (v: number | null | undefined, t?: number) => (v == null || t == null ? "idle" : v > t ? "crit" : "ok") as "crit" | "ok" | "idle";
  const b = BANNER[snap?.overall.status ?? "unknown"];
  const BIcon = b.icon;

  return (
    <>
      <PageHeader title="Command Center" subtitle="Live operational view of the monitored estate" />
      {m.error && <div className="mb-4"><ErrorNote>{m.error}. Start the backend or check NEXT_PUBLIC_API_URL.</ErrorNote></div>}

      <div className={cx("mb-5 flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3", b.cls)}>
        <BIcon className="size-5" aria-hidden />
        <div className="flex-1">
          <div className="font-semibold">{snap ? b.title : "Loading…"}</div>
          <div className="text-sm text-ink-2">{snap?.overall.reason}</div>
        </div>
        {snap && (
          <div className="flex items-center gap-2 text-xs text-ink-2">
            <span className="text-muted">{snap.target.service}</span> <StatusBadge status={snap.target.status} />
          </div>
        )}
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 2xl:grid-cols-8">
        {!snap ? Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-[92px]" />) : (
          <>
            <Stat label="CPU" icon={Cpu} value={pct(s?.cpu_percent)} sub={`threshold ${th?.cpu_percent}%`} tone={over(s?.cpu_percent, th?.cpu_percent)} />
            <Stat label="Memory" icon={MemoryStick} value={pct(s?.memory_percent)} sub={mb(s?.memory_mb)} tone={over(s?.memory_percent, th?.memory_percent)} />
            <Stat label="p95 latency" icon={Timer} value={ms(s?.latency_p95_ms)} sub={`p50 ${ms(s?.latency_p50_ms)}`} tone={over(s?.latency_p95_ms, th?.latency_p95_ms)} />
            <Stat label="Error rate" icon={Gauge} value={ratio(s?.error_rate)} sub={`${s?.request_rate ?? "—"} req/s`} tone={over(s?.error_rate, th?.error_rate)} />
            <Stat label="Availability" icon={Activity} value={ratio(snap.target.availability_10m, 2)} sub="last 10 min"
              tone={snap.target.availability_10m == null ? "idle" : snap.target.availability_10m >= 0.99 ? "ok" : "warn"} />
            <Stat label="Active incidents" icon={ShieldAlert} value={snap.incidents.active} tone={snap.incidents.active ? "crit" : "ok"} />
            <Stat label="Recovered" icon={CheckCircle2} value={snap.incidents.recovered} sub={`${snap.incidents.auto_resolved} auto-resolved`} />
            <Stat label="Avg time to recover" icon={Clock} value={duration(snap.incidents.mttr_avg_s)} sub="detection → verified" />
          </>
        )}
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-[1fr_340px]">
        <div className="space-y-5">
          <div className="grid gap-5 lg:grid-cols-2">
            {[
              { k: "cpu_percent" as const, l: "CPU utilisation", t: th?.cpu_percent, f: (v: number) => `${Math.round(v)}%`, max: 100 },
              { k: "latency_p95_ms" as const, l: "p95 API latency", t: th?.latency_p95_ms, f: (v: number) => ms(v),
                a: (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`) },
              { k: "error_rate" as const, l: "HTTP error rate", t: th?.error_rate, f: (v: number) => `${Math.round(v * 100)}%`, max: 1 },
              { k: "memory_percent" as const, l: "Memory utilisation", t: th?.memory_percent, f: (v: number) => `${Math.round(v)}%`, max: 100 },
            ].map((c) => (
              <Card key={c.k} title={c.l} action={<span className="text-xs text-muted">last 10 min · {snap?.target.service}</span>}>
                {h.data?.points.length ? (
                  <MetricChart points={h.data.points} metric={c.k} label={c.l} threshold={c.t} format={c.f} axisFormat={"a" in c ? c.a : undefined} domainMax={"max" in c ? c.max : undefined} />
                ) : h.loading ? <Skeleton className="h-[170px]" /> : <Empty title="No samples yet">Start the recovery agent to stream telemetry.</Empty>}
              </Card>
            ))}
          </div>

          <Card title="Active incidents" icon={ShieldAlert} action={<Link href="/incidents" className="text-xs text-cyan hover:underline">All incidents →</Link>}>
            {!activeList.length ? (
              <Empty icon={CheckCircle2} title="No active incidents" />
            ) : (
              <ul className="divide-y divide-line">
                {activeList.map((i) => (
                  <li key={i.id}>
                    <Link href={`/incidents/${i.id}`} className="flex flex-wrap items-center gap-3 py-2.5 hover:bg-panel-2/50">
                      <span className="font-mono text-xs text-muted">{i.code}</span>
                      <span className="flex-1 text-sm font-medium">{i.title}</span>
                      <SeverityBadge severity={i.severity} />
                      <IncidentStatusBadge status={i.status} />
                      <span className="w-20 text-right text-xs text-muted">{ago(i.detected_at)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="space-y-5">
          <InjectFailure agentOnline={!!snap?.agent.online} />
          <Card title="Recent events" icon={Activity}>
            <Timeline events={ev.data?.events ?? []} showIncident />
          </Card>
        </div>
      </div>
    </>
  );
}
