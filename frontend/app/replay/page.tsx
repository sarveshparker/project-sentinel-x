"use client";

import {
  ArrowLeftRight,
  ChevronLeft,
  ChevronRight,
  Clock,
  FileClock,
  GitBranch,
  LineChart,
  Lock,
  Pause,
  Play,
  ScrollText,
  ShieldCheck,
  Waypoints,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { type ReactNode, Suspense, useEffect, useState } from "react";
import { IncidentPicker } from "@/components/IncidentPicker";
import { Card, cx, Empty, ErrorNote, IncidentStatusBadge, PageHeader, Pill, SeverityBadge, Skeleton, Stat } from "@/components/ui";
import { useOperator } from "@/hooks/useOperator";
import { usePoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ACTION_LABEL, clock, duration, humanize, ms, stamp } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { Replay, ReplayStage, ReplayStageState } from "@/lib/types";

const MetricChart = dynamic(() => import("@/components/MetricChart").then((m) => m.MetricChart), {
  ssr: false,
  loading: () => <Skeleton className="h-[160px]" />,
});

const STEP_MS = 1400;

export default function ReplayPage() {
  return (
    <>
      <PageHeader
        n={sectionOf("/replay")}
        title="Incident Replay"
        subtitle="Reconstruct what happened, step by step, from what CODE HIRA actually recorded: samples, timeline events, diagnoses, approvals, operations and verifications. Where a record does not exist the step says so; nothing is filled in."
      />
      <Suspense fallback={<Skeleton className="h-96" />}>
        <IncidentPicker prefer={(i) => i.status === "recovered"} emptyTitle="No incidents to replay yet">
          {(id) => <ReplayView key={id} id={id} />}
        </IncidentPicker>
      </Suspense>
    </>
  );
}

function ReplayView({ id }: { id: number }) {
  const q = usePoll(() => api.replay(id), 5000, [id]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const rp = q.data?.incident.id === id ? q.data : null;
  const last = (rp?.stages.length ?? 1) - 1;

  useEffect(() => {
    if (!playing) return;
    const t = setTimeout(() => {
      if ((cursor ?? -1) >= last) setPlaying(false);
      else setCursor((c) => (c ?? -1) + 1);
    }, cursor == null ? 0 : STEP_MS);
    return () => clearTimeout(t);
  }, [playing, cursor, last]);

  if (q.error && !rp) return <ErrorNote>{q.error}</ErrorNote>;
  if (!rp) return <Skeleton className="h-96" />;

  const active = cursor == null ? null : rp.stages[cursor];
  const shown = (i: number) => cursor == null || i <= cursor;
  // The moment the cursor stands at: the latest recorded time at or before the current step.
  const until = cursor == null ? null : rp.stages.slice(0, cursor + 1).reduce<string | null>((t, s) => s.at ?? t, null);
  const go = (c: number | null) => { setPlaying(false); setCursor(c); };

  return (
    <div className="space-y-6">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <IncidentStatusBadge status={rp.incident.status} />
              <SeverityBadge severity={rp.incident.severity} />
              <span className="font-mono text-xs text-muted">{rp.incident.service}</span>
            </div>
            <h2 className="mt-2 text-2xl font-extrabold tracking-[-0.01em]">
              <Link href={`/incidents/${rp.incident.id}`} className="hover:underline">{rp.incident.code}</Link>
              <span className="font-semibold text-ink-2"> · {rp.incident.title}</span>
            </h2>
            <p className="mt-1 text-xs text-muted">Detected {stamp(rp.incident.detected_at)} · {rp.incident.resolved_at ? `closed ${stamp(rp.incident.resolved_at)}` : "still open"} · replay built {clock(rp.generated_at)}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Replay controls">
            <CtlButton label="Previous step" onClick={() => go(cursor == null ? last : Math.max(0, cursor - 1))} icon={ChevronLeft} />
            <button
              onClick={() => { if (playing) setPlaying(false); else { if (cursor == null || cursor >= last) setCursor(null); setPlaying(true); } }}
              className="inline-flex items-center gap-2 rounded-md bg-ink px-4 py-2 text-sm font-semibold text-white hover:bg-ink/90"
            >
              {playing ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
              {playing ? "Pause" : cursor != null && cursor < last ? "Resume" : "Play replay"}
            </button>
            <CtlButton label="Next step" onClick={() => go(cursor == null ? 0 : Math.min(last, cursor + 1))} icon={ChevronRight} />
            <button onClick={() => go(null)} disabled={cursor == null}
              className="rounded-md border border-line px-3 py-2 text-sm font-semibold text-ink-2 hover:border-line-strong disabled:opacity-40">
              Show all
            </button>
          </div>
        </div>
        <p className="mt-3 text-xs text-muted" aria-live="polite">
          {active ? <>Step {cursor! + 1} of {rp.stages.length}: <b className="text-ink">{active.label}</b>{active.at ? ` · ${clock(active.at)} (${rel(active.at, rp.incident.detected_at)})` : ""}</> : "Showing the whole incident. Press Play to step through it in order."}
        </p>
      </Card>

      <Durations d={rp.durations} />

      <div className="grid gap-6 2xl:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
        <Card title="What happened, in order" icon={Waypoints} action={<span>{rp.stages.filter((s) => s.state === "recorded").length} of {rp.stages.length} steps recorded</span>}>
          <ol className="relative">
            {rp.stages.map((s, i) => (
              <StageRow key={s.key} s={s} n={i + 1} detected={rp.incident.detected_at} last={i === last}
                dim={!shown(i)} current={cursor === i} onSelect={() => go(i)} />
            ))}
          </ol>
        </Card>

        <div className="min-w-0 space-y-6">
          <Charts rp={rp} active={active} />
          <BeforeAfter rp={rp} />
          <Relationships rp={rp} />
        </div>
      </div>

      <Events rp={rp} until={until} />
      <Audit id={id} />
    </div>
  );
}

function CtlButton({ label, onClick, icon: Icon }: { label: string; onClick: () => void; icon: typeof Play }) {
  return (
    <button onClick={onClick} aria-label={label} title={label}
      className="grid size-9 place-items-center rounded-md border border-line text-ink-2 hover:border-line-strong hover:text-ink">
      <Icon className="size-4" aria-hidden />
    </button>
  );
}

/** Signed time relative to detection, e.g. "T−4m 12s" or "T+70s". */
function rel(at: string, detected: string) {
  const s = (new Date(at).getTime() - new Date(detected).getTime()) / 1000;
  if (Math.abs(s) < 0.5) return "T+0s";
  return `T${s < 0 ? "−" : "+"}${duration(Math.abs(s))}`;
}

const STATE: Record<ReplayStageState, { dot: string; label: string | null }> = {
  recorded: { dot: "border-accent bg-accent", label: null },
  unavailable: { dot: "border-marigold bg-marigold/30", label: "Data unavailable" },
  not_applicable: { dot: "border-line-strong bg-panel-2", label: "Not applicable" },
  not_reached: { dot: "border-dashed border-line-strong bg-panel", label: "Not reached" },
};

function StageRow({ s, n, detected, last, dim, current, onSelect }: {
  s: ReplayStage; n: number; detected: string; last: boolean; dim: boolean; current: boolean; onSelect: () => void;
}) {
  const st = STATE[s.state];
  return (
    <li className={cx("relative grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-3 pb-5 transition-opacity", dim && "opacity-35", last && "pb-0")}>
      {!last && <span className="absolute left-[11px] top-6 h-[calc(100%-1.25rem)] w-px bg-line" aria-hidden />}
      <span className={cx("mt-1 size-[22px] rounded-full border-2", st.dot, current && "ring-4 ring-ink/15")} aria-hidden />
      <div className={cx("min-w-0 rounded-md", current && "-mx-2 bg-panel-2 px-2 py-1")}>
        <button onClick={onSelect} className="flex w-full flex-wrap items-baseline gap-x-2 text-left">
          <span className="font-mono text-[11px] text-muted">{String(n).padStart(2, "0")}</span>
          <span className="font-semibold">{s.label}</span>
          {st.label && <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">{st.label}</span>}
        </button>
        {s.at && (
          <p className="font-mono text-[11px] text-muted">
            <time dateTime={s.at}>{clock(s.at)}</time> · {rel(s.at, detected)}
          </p>
        )}
        <p className="mt-1 text-sm text-ink-2">{s.summary}</p>
        <StageDetail s={s} />
      </div>
    </li>
  );
}

function StageDetail({ s }: { s: ReplayStage }) {
  const rows: { k: string; v: ReactNode }[] = [];
  if (s.lead_s != null) rows.push({ k: "lead", v: `first breach ${duration(s.lead_s)} before detection` });
  s.diagnoses?.forEach((d) => rows.push({ k: `run ${d.run}`, v: `${humanize(d.category)} · ${d.engine} · ${d.verdict ?? "unchecked"} → ${ACTION_LABEL[d.action ?? ""] ?? humanize(d.action)}` }));
  s.approvals?.forEach((a) => rows.push({ k: clock(a.at), v: `${a.operator} ${a.decision} ${ACTION_LABEL[a.action] ?? humanize(a.action)}${a.comment ? ` — “${a.comment}”` : ""}` }));
  s.operations?.forEach((o) => rows.push({
    k: `op #${o.id}`,
    v: `${ACTION_LABEL[o.action] ?? humanize(o.action)} · ${o.status} · queued ${clock(o.queued_at)}, finished ${clock(o.finished_at)}${o.error ? ` · ${o.error}` : ""}`,
  }));
  s.verifications?.forEach((v) => rows.push({
    k: `check #${v.id}`,
    v: `${v.status} · ${(v.checks ?? []).filter((c) => c.passed).length}/${(v.checks ?? []).length} checks passed${v.reason ? ` · ${v.reason}` : ""}`,
  }));
  if (!rows.length) return null;
  return (
    <details className="mt-1.5 text-xs">
      <summary className="cursor-pointer font-semibold text-accent">Recorded detail ({rows.length})</summary>
      <dl className="mt-1.5 space-y-1 border-l border-line pl-3">
        {rows.map((r, i) => (
          <div key={i} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-2">
            <dt className="font-mono text-muted">{r.k}</dt>
            <dd className="text-ink-2">{r.v}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function Durations({ d }: { d: Replay["durations"] }) {
  const items = [
    { l: "Detection → verified", v: d.total_s, sub: "total recovery time" },
    { l: "First breach → detection", v: d.first_breach_to_detection_s, sub: "from stored samples" },
    { l: "Detection → diagnosis", v: d.detection_to_diagnosis_s, sub: "AI investigation" },
    { l: "Diagnosis → approval", v: d.diagnosis_to_approval_s, sub: "human decision" },
    { l: "Approval → executed", v: d.approval_to_execution_s, sub: "agent finished the action" },
    { l: "Executed → verified", v: d.execution_to_verified_s, sub: "verification window" },
  ];
  return (
    <section aria-label="Durations" className="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-6">
      {items.map((x) => <Stat key={x.l} label={x.l} value={duration(x.v)} sub={x.sub} icon={x.l.startsWith("Detection → verified") ? Clock : undefined} />)}
    </section>
  );
}

const t = (iso: string) => new Date(iso).getTime();

function Charts({ rp, active }: { rp: Replay; active: ReplayStage | null }) {
  const [zoom, setZoom] = useState<"incident" | "window">("incident");
  const th = rp.thresholds;
  const all = rp.metrics.points;
  const at = (k: string) => rp.stages.find((s) => s.key === k)?.at ?? null;
  // Never draw an empty stretch before the first stored sample; "around the incident" is first breach − 60 s to
  // close + 30 s (or now, while it is still open).
  const first = all.length ? t(all[0].ts) : t(rp.metrics.window_start);
  const domain: [number, number] = zoom === "window"
    ? [Math.max(t(rp.metrics.window_start), first), t(rp.metrics.window_end)]
    : [Math.max(first, t(at("metric_change") ?? rp.incident.detected_at) - 60_000),
      Math.min(t(rp.metrics.window_end), (at("final") ? t(at("final")!) : t(rp.metrics.window_end)) + 30_000)];
  const pts = all.filter((p) => t(p.ts) >= domain[0] && t(p.ts) <= domain[1]);
  const charts = [
    { k: "cpu_percent" as const, l: "CPU utilisation", t: th.cpu_percent, f: (v: number) => `${Math.round(v)}%`, max: 100 },
    { k: "latency_p95_ms" as const, l: "API response time (p95)", t: th.latency_p95_ms, f: (v: number) => ms(v), a: (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`) },
    { k: "error_rate" as const, l: "HTTP error rate", t: th.error_rate, f: (v: number) => `${Math.round(v * 100)}%`, max: 1 },
    { k: "memory_percent" as const, l: "Memory utilisation", t: th.memory_percent, f: (v: number) => `${Math.round(v)}%`, max: 100 },
  ];
  const markers = rp.stages
    .filter((s) => s.at && ["metric_change", "detection", "approval", "execution", "verification", "final"].includes(s.key))
    .map((s) => ({ at: s.at!, label: s.label, active: active?.key === s.key }));
  if (active?.at && !markers.some((m) => m.active)) markers.push({ at: active.at, label: active.label, active: true });

  return (
    <Card title="Metrics around the incident" icon={LineChart}
      action={all.length ? (
        <span role="tablist" aria-label="Time range" className="inline-flex rounded-md border border-line p-0.5">
          {(["incident", "window"] as const).map((z) => (
            <button key={z} role="tab" aria-selected={zoom === z} onClick={() => setZoom(z)}
              className={cx("rounded px-2 py-0.5 font-semibold", zoom === z ? "bg-ink text-white" : "text-ink-2 hover:text-ink")}>
              {z === "incident" ? "Around the incident" : "Full window"}
            </button>
          ))}
        </span>
      ) : null}>
      {!all.length ? (
        <Empty title="Metric samples unavailable">{capitalise(rp.metrics.source)}. The steps on the left still come from the incident&apos;s own records.</Empty>
      ) : (
        <>
          <div className="grid gap-5 md:grid-cols-2">
            {charts.map((c) => (
              <div key={c.k}>
                <p className="mono-label mb-1 text-muted">{c.l}</p>
                <MetricChart points={pts} metric={c.k} label={c.l} threshold={c.t} format={c.f} axisFormat={"a" in c ? c.a : undefined}
                  domainMax={"max" in c ? c.max : undefined} height={160} markers={markers} xDomain={domain}
                  seconds={domain[1] - domain[0] < 10 * 60_000} />
              </div>
            ))}
          </div>
          <p className="mt-3 text-xs text-muted">
            Showing {clock(new Date(domain[0]).toISOString())}–{clock(new Date(domain[1]).toISOString())}
            {rp.metrics.bucket_s ? `, worst value per ${rp.metrics.bucket_s} s` : ""}. Source: {rp.metrics.source}. Vertical rules mark recorded steps (breach, detection, approval, execution, verification, close);
            the dashed line is today&apos;s threshold. Each point is the worst value in its bucket, so short spikes stay visible.
          </p>
        </>
      )}
    </Card>
  );
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function BeforeAfter({ rp }: { rp: Replay }) {
  const ba = rp.before_after;
  return (
    <Card title="Before and after recovery" icon={ArrowLeftRight} action={ba ? <span>verification #{ba.verification_id} · {ba.status}</span> : null}>
      {!ba ? (
        <p className="text-sm text-muted">No verification was recorded for this incident, so there is no before/after measurement.</p>
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-line text-left text-xs text-muted">
                  <th className="py-2 pr-3 font-semibold">Metric</th>
                  <th className="py-2 pr-3 text-right font-semibold">Before</th>
                  <th className="py-2 text-right font-semibold">After</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {ba.rows.map((r) => (
                  <tr key={r.metric}>
                    <td className="py-2 pr-3 text-ink-2">{r.label}</td>
                    <td className="py-2 pr-3 text-right font-mono">{r.before_text}</td>
                    <td className="py-2 text-right font-mono font-semibold">{r.after_text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-muted">{ba.note}</p>
        </>
      )}
    </Card>
  );
}

function Relationships({ rp }: { rp: Replay }) {
  const r = rp.relationships;
  const empty = !r.demo_controls.length && !r.deployments.length && !r.previous_incident && !r.next_incident;
  return (
    <Card title="Related records" icon={GitBranch}>
      {empty ? <p className="text-sm text-muted">No related demo controls, deployments or incidents on this service.</p> : (
        <ul className="space-y-3 text-sm">
          {r.demo_controls.map((e) => (
            <li key={e.id} className="flex flex-wrap items-baseline gap-2">
              <Pill tone="warn">demo control</Pill>
              <span className="min-w-0 text-ink-2">{e.message}</span>
              <span className="font-mono text-xs text-muted">{duration(e.before_detection_s)} before detection</span>
            </li>
          ))}
          {r.deployments.map((d) => (
            <li key={d.id} className="flex flex-wrap items-baseline gap-2">
              <Pill tone="info">{d.kind}</Pill>
              <span className="font-mono">{d.from ?? "—"} → {d.to}</span>
              <span className="text-xs text-muted">health check {d.check_status ?? "—"}</span>
              <Link href="/rollback" className="text-xs font-semibold text-accent hover:underline">Deployments</Link>
            </li>
          ))}
          {r.previous_incident && (
            <li className="flex flex-wrap items-baseline gap-2">
              <span className="mono-label text-muted">Previous on this service</span>
              <Link href={`/replay?id=${r.previous_incident.id}`} className="font-semibold text-accent hover:underline">{r.previous_incident.code}</Link>
              <span className="text-ink-2">{r.previous_incident.title}</span>
              <span className="font-mono text-xs text-muted">{duration(r.previous_incident.gap_s)} earlier</span>
            </li>
          )}
          {r.next_incident && (
            <li className="flex flex-wrap items-baseline gap-2">
              <span className="mono-label text-muted">Next on this service</span>
              <Link href={`/replay?id=${r.next_incident.id}`} className="font-semibold text-accent hover:underline">{r.next_incident.code}</Link>
              <span className="text-ink-2">{r.next_incident.title}</span>
            </li>
          )}
        </ul>
      )}
    </Card>
  );
}

const SOURCE_TONE = { incident: "idle", "demo control": "warn", deployment: "info" } as const;

function Events({ rp, until }: { rp: Replay; until: string | null }) {
  const label = Object.fromEntries(rp.stages.map((s) => [s.key, s.label]));
  return (
    <Card title="Recorded events" icon={ScrollText} action={<span>{rp.events.length} events, oldest first</span>}>
      {!rp.events.length ? <p className="text-sm text-muted">No events recorded.</p> : (
        <div className="max-h-[28rem] overflow-auto">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-panel">
              <tr className="border-b border-line text-left text-xs text-muted">
                <th className="py-2 pr-3 font-semibold">Time</th>
                <th className="py-2 pr-3 font-semibold">Step</th>
                <th className="py-2 pr-3 font-semibold">Source</th>
                <th className="py-2 font-semibold">What was recorded</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rp.events.map((e) => (
                <tr key={`${e.source}-${e.id}`} className={cx("align-top transition-opacity", until && e.ts > until && "opacity-30")}>
                  <td className="whitespace-nowrap py-2 pr-3 font-mono text-xs">
                    {clock(e.ts)}<span className="block text-muted">{rel(e.ts, rp.incident.detected_at)}</span>
                  </td>
                  <td className="py-2 pr-3 text-xs text-ink-2">{e.stage ? label[e.stage] : "—"}</td>
                  <td className="py-2 pr-3"><Pill tone={SOURCE_TONE[e.source]}>{e.source === "incident" ? e.actor : e.source}</Pill></td>
                  <td className="py-2 text-ink-2">{e.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Audit({ id }: { id: number }) {
  const op = useOperator();
  return (
    <Card title="Audit trail" icon={FileClock} action={<span>operator only</span>}>
      {op ? <AuditRows id={id} /> : (
        <p className="flex items-center gap-2 text-sm text-muted">
          <Lock className="size-4" aria-hidden /> Sign in as an operator (top right) to see who approved, dispatched and executed each step. The server checks the key on every request.
        </p>
      )}
    </Card>
  );
}

function AuditRows({ id }: { id: number }) {
  const q = usePoll(() => api.replayAudit(id), 10000, [id]);
  if (q.error && !q.data) return <ErrorNote>{q.error}</ErrorNote>;
  if (!q.data) return <Skeleton className="h-24" />;
  if (!q.data.entries.length) return <p className="text-sm text-muted">No audit entries reference this incident.</p>;
  return (
    <ul className="divide-y divide-line text-sm">
      {q.data.entries.map((a) => (
        <li key={a.id} className="grid grid-cols-[6rem_minmax(0,1fr)] gap-3 py-2 max-sm:grid-cols-1">
          <span className="font-mono text-xs text-muted">{clock(a.ts)}</span>
          <span className="min-w-0">
            <span className="flex flex-wrap items-center gap-2">
              <ShieldCheck className="size-3.5 text-accent" aria-hidden />
              <b>{a.action}</b>
              <span className="font-mono text-xs">{a.target}</span>
              <Pill tone={a.outcome === "ok" || a.outcome === "success" ? "ok" : a.outcome === "denied" || a.outcome === "error" ? "crit" : "idle"}>{a.outcome}</Pill>
              <span className="text-xs text-muted">by {a.actor}</span>
            </span>
            {a.detail && <span className="mt-0.5 block text-xs text-muted">{a.detail}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
