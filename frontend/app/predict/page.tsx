"use client";

import { Activity, AlarmClock, BellRing, Calculator, History, Info, MessagesSquare, Siren, TrendingUp } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useState } from "react";
import { Card, cx, Empty, ErrorNote, IncidentStatusBadge, PageHeader, Pill, Skeleton } from "@/components/ui";
import { usePoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { clock, duration, humanize, ms, stamp } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { Predictions, RiskLevel, ServiceRisk, TrendMetric, TrendState } from "@/lib/types";

const TrendChart = dynamic(() => import("@/components/TrendChart").then((m) => m.TrendChart), {
  ssr: false,
  loading: () => <Skeleton className="h-[170px]" />,
});

/** Minutes as people say them: one decimal under 10, whole minutes under 90, then hours. */
const mins = (m: number) => (m < 10 ? `${m.toFixed(1)} min` : m < 90 ? `${Math.round(m)} min` : `${(m / 60).toFixed(1)} h`);

const WINDOW_LABEL: Record<number, string> = { 15: "15 min", 60: "1 hour", 360: "6 hours", 1440: "24 hours" };

// Predictions never use the crimson "critical" tone: that is reserved for real incidents.
const LEVEL_TONE: Record<RiskLevel, Parameters<typeof Pill>[0]["tone"]> = { high: "high", elevated: "warn", low: "info", minimal: "idle" };
const LEVEL_RING: Record<RiskLevel, string> = {
  high: "border-high text-high",
  elevated: "border-marigold text-ink",
  low: "border-accent/50 text-accent-deep",
  minimal: "border-line-strong text-muted",
};
const STATE: Record<TrendState, { tone: Parameters<typeof Pill>[0]["tone"]; label: string }> = {
  rising: { tone: "warn", label: "Rising" },
  above_threshold: { tone: "high", label: "Over threshold now" },
  mixed: { tone: "info", label: "Changed direction" },
  falling: { tone: "info", label: "Falling" },
  stable: { tone: "ok", label: "Stable" },
  insufficient_data: { tone: "idle", label: "Not enough data" },
};
const FORMAT: Record<TrendMetric["metric"], { f: (v: number) => string; ceiling?: number }> = {
  cpu_percent: { f: (v) => `${Math.round(v)}%`, ceiling: 100 },
  memory_percent: { f: (v) => `${Math.round(v)}%`, ceiling: 100 },
  latency_p95_ms: { f: (v) => ms(v) },
  error_rate: { f: (v) => `${(v * 100).toFixed(v < 0.1 ? 1 : 0)}%`, ceiling: 1 },
};

export default function PredictPage() {
  const [win, setWin] = useState(15);
  const q = usePoll(() => api.predictions(win), win === 15 ? 10000 : 30000, [win]);
  const d = q.data?.window_min === win ? q.data : null;

  return (
    <>
      <PageHeader
        n={sectionOf("/predict")}
        title="Predict"
        subtitle="Early warning from trends in recorded metrics. A predicted risk says where a trend is heading if nothing changes; it is not a promise that anything will fail. Confirmed incidents and detected anomalies are listed separately."
      />

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="Look-back window" className="inline-flex rounded-md border border-line bg-panel p-1">
          {[15, 60, 360, 1440].map((w) => (
            <button key={w} role="tab" aria-selected={win === w} onClick={() => setWin(w)}
              className={cx("rounded px-3 py-1.5 text-sm font-semibold", win === w ? "bg-ink text-white" : "text-ink-2 hover:text-ink")}>
              {WINDOW_LABEL[w]}
            </button>
          ))}
        </div>
        <span className="text-xs text-muted">{d ? `Model ${d.method.model} · computed ${clock(d.computed_at)}` : "loading"}</span>
        <Link href="/copilot" className="ml-auto inline-flex items-center gap-1.5 text-sm font-semibold text-accent hover:underline">
          <MessagesSquare className="size-4" aria-hidden /> Ask the Copilot about risks
        </Link>
      </div>

      {q.error && !d && <div className="mb-6"><ErrorNote>{q.error}</ErrorNote></div>}
      {!d ? <Skeleton className="h-96" /> : (
        <div className="space-y-6">
          <p className="flex items-start gap-2 rounded-md border border-line border-l-4 border-l-marigold bg-panel px-4 py-3 text-sm text-ink-2">
            <Info className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
            <span>{d.method.disclaimer} No accuracy figure is shown because it has not been measured.</span>
          </p>
          <Separation d={d} />
          <div className="grid gap-6 2xl:grid-cols-[minmax(0,1fr)_380px]">
            <section aria-label="Services" className="min-w-0 space-y-6">
              {!d.services.length ? (
                <Card><Empty icon={Activity} title="No metric data yet">Predictions appear once the agent has been sending telemetry for a few minutes.</Empty></Card>
              ) : d.services.map((s) => <ServiceCard key={s.service} s={s} win={win} />)}
            </section>
            <aside className="space-y-6">
              <Warnings d={d} />
              <Method d={d} />
            </aside>
          </div>
        </div>
      )}
    </>
  );
}

function Separation({ d }: { d: Predictions }) {
  return (
    <section aria-label="Incidents, anomalies and predicted risks" className="grid gap-4 lg:grid-cols-3">
      <Card title={`Confirmed incidents · ${d.confirmed_incidents.length}`} icon={Siren} tone={d.confirmed_incidents.length ? "crit" : undefined}>
        <p className="mb-2 text-xs text-muted">Opened by CODE HIRA and still active. These are happening, not predicted.</p>
        {d.confirmed_incidents.length ? (
          <ul className="space-y-1.5 text-sm">
            {d.confirmed_incidents.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center gap-2">
                <Link href={`/incidents/${i.id}`} className="font-semibold text-accent hover:underline">{i.code}</Link>
                <span className="min-w-0 text-ink-2">{i.title}</span>
                <IncidentStatusBadge status={i.status} />
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-ink-2">None active.</p>}
      </Card>
      <Card title={`Detected anomalies · ${d.anomalies.length}`} icon={Activity} tone={d.anomalies.length ? "attention" : undefined}>
        <p className="mb-2 text-xs text-muted">Samples over a threshold, or failing health checks, in the last 5 minutes.</p>
        {d.anomalies.length ? (
          <ul className="space-y-1.5 text-sm">
            {d.anomalies.map((a) => (
              <li key={`${a.service}-${a.metric}`} className="text-ink-2">
                <span className="font-mono text-xs text-muted">{a.service}</span> {a.message}
                {a.incident && <> · <Link href={`/incidents/${a.incident.id}`} className="font-semibold text-accent hover:underline">{a.incident.code}</Link></>}
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-ink-2">Nothing over a threshold right now.</p>}
      </Card>
      <Card title={`Predicted risks · ${d.predicted_risks.length}`} icon={TrendingUp}>
        <p className="mb-2 text-xs text-muted">A statistically significant rising trend. Not an incident, and it may not happen.</p>
        {d.predicted_risks.length ? (
          <ul className="space-y-1.5 text-sm">
            {d.predicted_risks.map((r) => (
              <li key={`${r.service}-${r.metric}`} className="text-ink-2">
                <span className="font-mono text-xs text-muted">{r.service}</span> <b>{r.label}</b> rising
                {r.eta ? `: about ${mins(r.eta.minutes)} to ${r.eta.threshold_text} if it continues` : ", no reliable time-to-threshold"}
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-ink-2">No rising trend in the last {WINDOW_LABEL[d.window_min]}.</p>}
      </Card>
    </section>
  );
}

function ServiceCard({ s, win }: { s: ServiceRisk; win: number }) {
  const r = s.risk;
  return (
    <Card>
      <div className="flex flex-wrap items-start gap-4">
        <div className={cx("grid size-20 shrink-0 place-items-center rounded-full border-4 bg-panel", LEVEL_RING[r.level])} aria-label={`Risk score ${r.score} of 100`}>
          <span className="metric text-3xl font-semibold leading-none">{r.score}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Pill tone={LEVEL_TONE[r.level]}>Predicted risk · {r.level_label}</Pill>
            {s.active_incident && (
              <Link href={`/incidents/${s.active_incident.id}`} className="text-sm font-semibold text-accent hover:underline">
                {s.active_incident.code} active
              </Link>
            )}
          </div>
          <h2 className="mt-2 font-mono text-xl font-semibold">{s.service}</h2>
          <p className="mt-1 text-xs text-muted">
            {s.samples.toLocaleString()} samples over the last {WINDOW_LABEL[win]}, from {s.source === "samples" ? "raw samples (15 s buckets)" : "per-minute roll-ups"}.
            {s.restart_at && ` Restarted at ${clock(s.restart_at)}: trends use only data since then.`}
          </p>
        </div>
      </div>

      <h3 className="mono-label mb-2 mt-5 text-muted">Why this score</h3>
      <ul className="space-y-2.5">
        {r.factors.map((f) => (
          <li key={f.key} className="grid grid-cols-[minmax(0,11rem)_minmax(0,1fr)_3.5rem] items-center gap-x-3 gap-y-1 text-sm max-sm:grid-cols-[minmax(0,1fr)_3.5rem]">
            <span className="font-semibold text-ink-2">{f.label}</span>
            <span className="h-2 overflow-hidden rounded-full bg-line max-sm:order-3 max-sm:col-span-2" aria-hidden>
              <span className="block h-full rounded-full bg-accent" style={{ width: `${(f.points / f.max) * 100}%` }} />
            </span>
            <span className="text-right font-mono text-xs">{f.points}/{f.max}</span>
            <span className="col-span-full text-xs text-muted sm:col-start-2">{f.reason}</span>
          </li>
        ))}
      </ul>

      <div className="mt-6 flex flex-wrap items-center justify-between gap-2">
        <h3 className="mono-label text-muted">Trends</h3>
        <Legend />
      </div>
      <div className="mt-3 grid gap-6 lg:grid-cols-2">
        {s.metrics.map((m) => <MetricTrend key={m.metric} m={m} win={win} />)}
      </div>

      <Recurrence s={s} />
    </Card>
  );
}

function Legend() {
  const item = "inline-flex items-center gap-1.5";
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted" aria-label="Chart legend">
      <li className={item}><span className="h-0.5 w-5 bg-accent" aria-hidden />observed (average)</li>
      <li className={item}><span className="w-5 border-t-2 border-dashed border-ink" aria-hidden />fitted trend</li>
      <li className={item}><span className="w-5 border-t-2 border-dotted border-ink" aria-hidden />projection, if defensible</li>
      <li className={item}><span className="w-5 border-t border-dashed border-marigold" aria-hidden />threshold</li>
    </ul>
  );
}

function MetricTrend({ m, win }: { m: TrendMetric; win: number }) {
  const st = STATE[m.state];
  return (
    <div className="min-w-0">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <span className="font-semibold">{m.label}</span>
        <Pill tone={st.tone}>{st.label}</Pill>
        <span className="ml-auto font-mono text-xs text-muted">now {m.last_text}</span>
      </div>
      {m.points.length ? <TrendChart m={m} format={FORMAT[m.metric].f} ceiling={FORMAT[m.metric].ceiling} seconds={win <= 60} height={150} />
        : <p className="py-8 text-center text-sm text-muted">—</p>}
      {m.fit && (
        <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 font-mono text-[11px] text-muted">
          <div><dt className="inline">slope </dt><dd className="inline text-ink-2">{m.fit.slope_text}</dd></div>
          <div><dt className="inline">R² </dt><dd className="inline text-ink-2">{m.fit.r2.toFixed(2)}</dd></div>
          <div><dt className="inline">points </dt><dd className="inline text-ink-2">{m.fit.n}</dd></div>
          <div><dt className="inline">t </dt><dd className="inline text-ink-2">{m.fit.t == null ? "∞" : m.fit.t.toFixed(1)}</dd></div>
        </dl>
      )}
      <p className="mt-1.5 text-sm text-ink-2">{m.summary}</p>
      {m.eta ? (
        <p className="mt-1.5 flex items-start gap-1.5 rounded border border-marigold/60 bg-marigold/10 px-2.5 py-1.5 text-xs text-ink">
          <AlarmClock className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>
            Estimated time to {m.eta.threshold_text}: <b>about {mins(m.eta.minutes)}</b> (around {clock(m.eta.at)}),
            range {mins(m.eta.low_minutes)} to {m.eta.high_minutes != null ? mins(m.eta.high_minutes) : "beyond the observed span"}.
          </span>
        </p>
      ) : m.state === "rising" ? <p className="mt-1 text-xs text-muted">{m.eta_note}</p> : null}
    </div>
  );
}

function Recurrence({ s }: { s: ServiceRisk }) {
  const r = s.recurrence;
  return (
    <div className="mt-6 border-t border-line pt-4">
      <h3 className="mono-label mb-2 flex items-center gap-1.5 text-muted"><History className="size-3.5" aria-hidden /> Incident history, last {r.days} days</h3>
      {!r.count ? <p className="text-sm text-ink-2">No incidents on this service.</p> : (
        <>
          <p className="text-sm text-ink-2">
            {r.count} incident{r.count === 1 ? "" : "s"}
            {r.repeated.length ? `; repeated: ${r.repeated.map((x) => `${humanize(x.category)} ×${x.count}`).join(", ")}` : ""}
            {r.median_gap_hours != null ? `; median gap ${duration(r.median_gap_hours * 3600)}` : ""}.
            {" "}History raises the risk score; it is not used to predict when the next one happens.
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {r.incidents.map((i) => (
              <Link key={i.id} href={`/replay?id=${i.id}`} title={`${i.title} · ${stamp(i.detected_at)}`}
                className="rounded border border-line bg-panel px-2 py-0.5 font-mono text-xs hover:border-accent">
                {i.code} · {humanize(i.category)}
              </Link>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function Warnings({ d }: { d: Predictions }) {
  return (
    <Card title="Early-warning alerts, 24 h" icon={BellRing} action={<span>recorded on the timeline</span>}>
      <p className="mb-3 text-xs text-muted">
        Recorded when a defensible estimate says a threshold is under an hour away; at most one per service and metric every 30 min. They never open an incident.
      </p>
      {!d.early_warnings.length ? <p className="text-sm text-ink-2">No early warnings in the last 24 hours.</p> : (
        <ul className="divide-y divide-line text-sm">
          {d.early_warnings.map((e) => (
            <li key={e.id} className="py-2">
              <span className="font-mono text-xs text-muted">{stamp(e.ts)}</span>
              <p className="text-ink-2">{e.message}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Method({ d }: { d: Predictions }) {
  const m = d.method;
  return (
    <Card title="How predictions work" icon={Calculator} action={<span>{m.model}</span>}>
      <dl className="space-y-2.5 text-sm">
        <div><dt className="font-semibold">Fit</dt><dd className="text-ink-2">{m.fit}</dd></div>
        <div><dt className="font-semibold">Significance</dt><dd className="text-ink-2">{m.significance}</dd></div>
        <div><dt className="font-semibold">Time to threshold</dt><dd className="text-ink-2">{m.time_to_threshold}</dd></div>
      </dl>
      <h3 className="mono-label mb-2 mt-4 text-muted">Risk score (100 points)</h3>
      <ul className="divide-y divide-line text-sm">
        {d.risk_factors.map((f) => (
          <li key={f.key} className="py-2">
            <div className="flex items-baseline justify-between gap-3"><span className="font-semibold">{f.label}</span><span className="font-mono text-xs text-muted">max {f.max}</span></div>
            <p className="mt-0.5 text-xs text-muted">{f.rule}</p>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted">Levels: {d.levels.map((l) => `${l.label} ≥ ${l.min_score}`).join(", ")}.</p>
      <h3 className="mono-label mb-2 mt-4 text-muted">Limits</h3>
      <ul className="list-disc space-y-1 pl-4 text-xs text-ink-2">
        {m.caveats.map((c) => <li key={c}>{c}</li>)}
      </ul>
    </Card>
  );
}
