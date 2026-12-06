"use client";

import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  FlaskConical,
  Gauge,
  ListOrdered,
  MemoryStick,
  Radio,
  ShieldAlert,
  ShieldCheck,
  Timer,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { Timeline } from "@/components/Timeline";
import { Card, cx, Empty, ErrorNote, IncidentStatusBadge, PageHeader, PillLink, SeverityBadge, Skeleton, Stat, StatusBadge } from "@/components/ui";
import { useMetricHistory } from "@/hooks/useMetricHistory";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ACTION_LABEL, ago, clock, duration, mb, ms, pct, ratio } from "@/lib/format";
import type { OverallStatus } from "@/lib/types";

// PERF-001: recharts is loaded after first paint; the placeholder has the chart's exact height.
const MetricChart = dynamic(() => import("@/components/MetricChart").then((m) => m.MetricChart), {
  ssr: false,
  loading: () => <Skeleton className="h-[150px]" />,
});

// The overall status is the page's headline. Critical turns the whole panel crimson with white text.
const HEALTH: Record<OverallStatus, { Icon: typeof Activity; title: string; panel: string; icon: string }> = {
  healthy: { Icon: CheckCircle2, title: "All systems operational", panel: "border-line border-l-ok", icon: "text-ok" },
  warning: { Icon: AlertTriangle, title: "Anomalous behaviour observed", panel: "border-line border-l-marigold", icon: "text-warn" },
  degraded: { Icon: ShieldAlert, title: "Incident in progress", panel: "border-line border-l-high", icon: "text-high" },
  critical: { Icon: AlertOctagon, title: "Critical incident", panel: "border-crit bg-crit text-on-crit", icon: "text-white" },
  unknown: { Icon: Radio, title: "Waiting for telemetry", panel: "border-line border-l-line-strong", icon: "text-muted" },
};

export default function CommandCentre() {
  const m = useSharedPoll("metrics", api.metrics, 2000);
  const h = useMetricHistory(10, 3000);
  const svc = useSharedPoll("services", api.services, 2500);
  // Shared with the shell's banner and nav badge (same request).
  const inc = useSharedPoll("incidents:active:20", () => api.incidents("active", 20), 2500);
  const ev = useSharedPoll("events:24", () => api.events(24), 3000);

  const snap = m.data;
  const s = snap?.target.sample;
  const th = snap?.thresholds;
  const active = inc.data?.incidents ?? [];
  const pending = active.filter((i) => i.status === "awaiting_approval" || i.status === "recovery_failed");
  const over = (v: number | null | undefined, t?: number) => (v == null || t == null ? "idle" : v > t ? "crit" : "ok") as "crit" | "ok" | "idle";
  const status = snap?.overall.status ?? "unknown";
  const hs = HEALTH[status];
  const crit = status === "critical";
  const monitored = svc.data?.services.filter((x) => x.status !== "inactive").length;

  return (
    <>
      <PageHeader
        n={1}
        title="Command Centre"
        subtitle="System health, live measurements and every step CODE HIRA takes, from detection to verified recovery."
      />

      {m.error && <div className="mb-6"><ErrorNote>{m.error}. Start the backend or check NEXT_PUBLIC_API_URL.</ErrorNote></div>}

      {/* System health overview */}
      <section aria-live="polite" aria-label="System health" className={cx("rounded-xl border border-l-[6px] p-6 md:p-8", crit ? hs.panel : cx("bg-panel", hs.panel))}>
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] lg:items-center">
          <div>
            <p className={cx("mono-label", crit ? "text-white/80" : "text-muted")}>Overall system health</p>
            <div className="mt-3 flex items-start gap-3 md:gap-4">
              <hs.Icon className={cx("mt-1 size-9 shrink-0 md:size-12", hs.icon, crit && "pulse-dot")} aria-hidden />
              <h2 className="text-[34px] font-extrabold leading-[1.02] tracking-[-0.035em] md:text-[56px]">
                {snap ? hs.title : "Connecting…"}
              </h2>
            </div>
            {snap && (
              <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
                <p className={cx("text-base md:text-lg", crit ? "text-white/90" : "text-ink-2")}>{snap.overall.reason}</p>
                <span className={cx("inline-flex items-center gap-2 font-mono text-xs", crit ? "text-white/85" : "text-muted")}>
                  {snap.target.service} <StatusBadge status={snap.target.status} />
                </span>
              </div>
            )}
          </div>
          <dl className={cx("grid grid-cols-2 gap-px overflow-hidden rounded-lg border", crit ? "border-white/30 bg-white/30" : "border-line bg-line")}>
            {[
              { k: "Monitored services", v: monitored ?? "—" },
              { k: "Active incidents", v: snap?.incidents.active ?? "—", alert: !!snap?.incidents.active },
              { k: "Resolved incidents", v: snap ? snap.incidents.recovered + snap.incidents.auto_resolved : "—" },
              { k: "Avg time to recover", v: duration(snap?.incidents.mttr_avg_s) },
            ].map((x) => (
              <div key={x.k} className={cx("px-4 py-3.5", crit ? "bg-crit" : "bg-panel")}>
                <dt className={cx("mono-label", crit ? "text-white/75" : "text-muted")}>{x.k}</dt>
                <dd className={cx("metric mt-1.5 text-[30px] font-semibold leading-none", !crit && x.alert && "text-crit")}>{x.v}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      {/* Live measurements */}
      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        {!snap ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-[98px]" />) : (
          <>
            <Stat label="CPU" icon={Cpu} value={pct(s?.cpu_percent)} sub={`threshold ${th?.cpu_percent}%`} tone={over(s?.cpu_percent, th?.cpu_percent)} />
            <Stat label="Memory" icon={MemoryStick} value={pct(s?.memory_percent)} sub={`${mb(s?.memory_mb)} · threshold ${th?.memory_percent}%`} tone={over(s?.memory_percent, th?.memory_percent)} />
            <Stat label="API latency p95" icon={Timer} value={ms(s?.latency_p95_ms)} sub={`p50 ${ms(s?.latency_p50_ms)} · threshold ${ms(th?.latency_p95_ms)}`} tone={over(s?.latency_p95_ms, th?.latency_p95_ms)} />
            <Stat label="HTTP error rate" icon={Gauge} value={ratio(s?.error_rate)} sub={`${s?.request_rate ?? "—"} req/s`} tone={over(s?.error_rate, th?.error_rate)} />
            <Stat label="Availability" icon={Activity} value={ratio(snap.target.availability_10m, 2)} sub="last 10 min"
              tone={snap.target.availability_10m == null ? "idle" : snap.target.availability_10m >= 0.99 ? "ok" : "crit"} />
          </>
        )}
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(340px,1fr)]">
        {/* Large incident and recovery timeline */}
        <Card
          title="Incident & recovery timeline"
          icon={ListOrdered}
          action={<span>Detect → investigate → approve → execute → verify · live</span>}
        >
          <div className="max-h-[640px] overflow-y-auto pr-1">
            <Timeline events={ev.data?.events ?? []} showIncident />
          </div>
        </Card>

        <div className="space-y-6">
          {/* Recovery approval area */}
          <Card title="Awaiting your approval" icon={ShieldCheck} tone={pending.length ? "attention" : undefined}>
            {!pending.length ? (
              <Empty icon={CheckCircle2} title="Nothing waiting for approval">
                Recovery actions appear here once the AI has diagnosed an incident.
              </Empty>
            ) : (
              <ul className="space-y-3">
                {pending.map((i) => (
                  <li key={i.id} className="rounded-md border border-line bg-panel-2 p-3.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-muted">{i.code}</span>
                      <SeverityBadge severity={i.severity} />
                      <IncidentStatusBadge status={i.status} />
                    </div>
                    <p className="mt-1.5 font-semibold leading-snug">{i.title}</p>
                    {i.recommended_action && (
                      <p className="mt-1 text-xs text-ink-2">
                        Recommended: <b>{ACTION_LABEL[i.recommended_action] ?? i.recommended_action}</b>
                        {i.confidence != null && ` · confidence ${Math.round(i.confidence * 100)}%`}
                      </p>
                    )}
                    <Link
                      href={`/recovery?id=${i.id}`}
                      className="mt-3 inline-flex items-center gap-2 rounded-md bg-accent px-3.5 py-2 text-[12.5px] font-bold text-white shadow-[0_2px_0_#105c3c] hover:bg-accent-deep"
                    >
                      Review &amp; approve recovery <ArrowRight className="size-3.5" aria-hidden />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="Active incidents" icon={ShieldAlert} action={<Link href="/incidents" className="font-semibold text-accent hover:underline">All incidents →</Link>}>
            {!active.length ? (
              <Empty icon={CheckCircle2} title="No active incidents" />
            ) : (
              <ul className="-my-2 divide-y divide-line">
                {active.slice(0, 8).map((i) => (
                  <li key={i.id}>
                    <Link href={`/incidents/${i.id}`} className="flex flex-wrap items-center gap-2 py-2.5 hover:text-accent">
                      <span className="font-mono text-xs text-muted">{i.code}</span>
                      <span className="min-w-0 flex-1 truncate text-sm font-semibold">{i.title}</span>
                      <SeverityBadge severity={i.severity} />
                      <span className="w-16 text-right text-xs text-muted">{ago(i.detected_at)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="Failure Injection Lab" icon={FlaskConical}>
            <p className="text-sm text-ink-2">
              Run a controlled CPU, memory, latency or stop failure against the authorized test application, then watch
              CODE HIRA detect, diagnose and recover it.
            </p>
            <div className="mt-4"><PillLink href="/lab">Open the Lab</PillLink></div>
          </Card>
        </div>
      </div>

      {/* Compact trend charts */}
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        {[
          { k: "cpu_percent" as const, l: "CPU utilisation (%)", t: th?.cpu_percent, f: (v: number) => `${Math.round(v)}%`, max: 100 },
          { k: "latency_p95_ms" as const, l: "API response time p95 (ms)", t: th?.latency_p95_ms, f: (v: number) => ms(v),
            a: (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`) },
        ].map((c) => (
          <Card key={c.k} title={c.l} action={<Link href="/monitoring" className="font-semibold text-accent hover:underline">Live Monitoring →</Link>}>
            {h.data?.points.length ? (
              <MetricChart points={h.data.points} metric={c.k} label={c.l} threshold={c.t} format={c.f} axisFormat={"a" in c ? c.a : undefined} domainMax={"max" in c ? c.max : undefined} height={150} />
            ) : h.loading ? <Skeleton className="h-[150px]" /> : <Empty title="No samples yet">Start the recovery agent to stream telemetry.</Empty>}
            <p className="mt-2 text-[11px] text-muted">Last 10 minutes · updated {clock(h.data?.points.at(-1)?.ts)}</p>
          </Card>
        ))}
      </div>
    </>
  );
}
