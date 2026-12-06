"use client";

import {
  BadgeCheck,
  Calculator,
  CheckCircle2,
  Cpu,
  Gauge,
  Info,
  Lightbulb,
  ListChecks,
  MemoryStick,
  MessagesSquare,
  PiggyBank,
  ShieldAlert,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Card, cx, Empty, ErrorNote, PageHeader, Pill, Skeleton, Stat } from "@/components/ui";
import { usePoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { clock, mb, stamp } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { EstimatedSavings, Money, Optimization, OptimizationCheck, OptimizationFinding, ServiceUsage, VerifiedSaving } from "@/lib/types";

type Tone = Parameters<typeof Pill>[0]["tone"];

const WINDOWS = [60, 1440, 10080] as const;
const WINDOW_LABEL: Record<number, string> = { 60: "1 hour", 1440: "24 hours", 10080: "7 days" };

// A saving is an opportunity, not an alarm: it never uses the incident colours.
const IMPACT: Record<OptimizationFinding["impact"], { tone: Tone; label: string }> = {
  saving: { tone: "info", label: "Possible saving" },
  risk: { tone: "warn", label: "Resource risk" },
  efficiency: { tone: "idle", label: "Efficiency" },
};

const VERIFIED: Record<VerifiedSaving["status"], { tone: Tone; label: string }> = {
  verified: { tone: "ok", label: "Verified" },
  measuring: { tone: "idle", label: "Still measuring" },
  not_verified: { tone: "high", label: "Not verified" },
};

const OUTCOME: Record<OptimizationCheck["outcome"], string> = {
  no_finding: "Nothing to recommend",
  not_enough_data: "Not enough data",
  unknown: "Cannot be checked",
};

/** Money in the configured currency; an unrecognised currency code falls back to "12.34 XYZ". */
function money(m: Money | null | undefined) {
  if (!m) return null;
  let v: string;
  try {
    v = new Intl.NumberFormat(undefined, { style: "currency", currency: m.currency }).format(m.amount);
  } catch {
    v = `${m.amount.toFixed(2)} ${m.currency}`;
  }
  return `${v} per ${m.per}`;
}

export default function OptimizePage() {
  const [win, setWin] = useState(1440);
  const q = usePoll(() => api.optimize(win), 60000, [win]);
  const d = q.data?.window_min === win ? q.data : null;

  return (
    <>
      <PageHeader
        n={sectionOf("/optimize")}
        title="Optimize"
        subtitle="A read-only review of how much memory and CPU each service uses against what it is given. Recommendations are manual steps for you to weigh; estimated savings are kept apart from savings CODE HIRA has actually observed."
      />

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="Look-back window" className="inline-flex rounded-md border border-line bg-panel p-1">
          {WINDOWS.map((w) => (
            <button key={w} role="tab" aria-selected={win === w} onClick={() => setWin(w)}
              className={cx("rounded px-3 py-1.5 text-sm font-semibold", win === w ? "bg-ink text-white" : "text-ink-2 hover:text-ink")}>
              {WINDOW_LABEL[w]}
            </button>
          ))}
        </div>
        <span className="text-xs text-muted">{d ? `From per-minute roll-ups · computed ${clock(d.computed_at)}` : "loading"}</span>
        <Link href="/copilot" className="ml-auto inline-flex items-center gap-1.5 text-sm font-semibold text-accent hover:underline">
          <MessagesSquare className="size-4" aria-hidden /> Ask the Copilot about waste
        </Link>
      </div>

      {q.error && !d && <div className="mb-6"><ErrorNote>{q.error}</ErrorNote></div>}
      {!d ? <Skeleton className="h-96" /> : (
        <div className="space-y-6">
          <p className="flex items-start gap-2 rounded-md border border-line border-l-4 border-l-marigold bg-panel px-4 py-3 text-sm text-ink-2">
            <Info className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
            <span>{d.method.disclaimer}</span>
          </p>

          <Totals d={d} />

          <div className="grid gap-6 2xl:grid-cols-[minmax(0,1fr)_400px]">
            <section aria-label="Recommendations" className="min-w-0 space-y-4">
              <h2 className="mono-label flex items-center gap-2 text-ink">
                <Lightbulb className="size-3.5 text-accent" aria-hidden /> Recommendations · {d.findings.length}
              </h2>
              {!d.findings.length ? (
                <Card>
                  <Empty icon={CheckCircle2} title={d.services.length ? "Nothing to recommend in this window" : "No metric data yet"}>
                    {d.services.length
                      ? "Every rule was checked; the results are listed below."
                      : "Recommendations appear once the agent has been sending telemetry for at least 30 minutes."}
                  </Empty>
                </Card>
              ) : d.findings.map((f, i) => <FindingCard key={`${f.kind}-${f.service}-${i}`} f={f} />)}
              <Checks checks={d.checks} />
            </section>
            <aside className="min-w-0 space-y-6">
              <Usage d={d} />
              <Verified d={d} />
              <Method d={d} />
            </aside>
          </div>
        </div>
      )}
    </>
  );
}

function Totals({ d }: { d: Optimization }) {
  const est = money(d.estimated.money);
  const ver = money(d.verified.money);
  const counts = d.findings.reduce<Record<string, number>>((a, f) => ({ ...a, [f.impact]: (a[f.impact] ?? 0) + 1 }), {});
  return (
    <section aria-label="Savings summary" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Stat
        label="Estimated memory saving"
        icon={PiggyBank}
        value={d.estimated.memory_mb ? mb(d.estimated.memory_mb) : "—"}
        sub={<>Estimate, not verified. {d.estimated.note}</>}
      />
      <Stat
        label="Estimated cost saving"
        icon={Calculator}
        value={est ?? "—"}
        sub={d.pricing.configured
          ? `At ${d.pricing.price_gb_month} ${d.pricing.currency} per GB-month, which you configured.`
          : d.pricing.note}
      />
      <Stat
        label="Verified saving"
        icon={BadgeCheck}
        value={d.verified.memory_mb ? mb(d.verified.memory_mb) : "0 MB"}
        sub={<>{ver ? `${ver}. ` : ""}{d.verified.note}</>}
      />
      <Stat
        label="Recommendations"
        icon={Lightbulb}
        value={d.findings.length}
        sub={d.findings.length
          ? Object.entries(counts).map(([k, n]) => `${n} ${IMPACT[k as OptimizationFinding["impact"]].label.toLowerCase()}`).join(" · ")
          : `in the last ${WINDOW_LABEL[d.window_min]}`}
      />
    </section>
  );
}

function SavingBox({ s }: { s: EstimatedSavings }) {
  const amount = s.memory_mb != null ? mb(s.memory_mb)
    : s.memory_mb_hours != null ? `${s.memory_mb_hours.toLocaleString()} MB-hours`
    : s.cpu_core_minutes != null ? `${s.cpu_core_minutes} CPU core-minutes` : "—";
  const m = money(s.money);
  return (
    <div className="mt-3 rounded-md border border-dashed border-line-strong bg-panel-2/40 px-3 py-2 text-sm">
      <p className="flex flex-wrap items-baseline gap-x-2">
        <span className="mono-label text-muted">Estimated, not verified</span>
        <span className="font-mono font-semibold text-ink">{amount}</span>
        {m && <span className="font-mono text-ink-2">≈ {m}</span>}
      </p>
      <p className="mt-0.5 text-xs text-muted">
        {s.basis}.{!s.counts_toward_total && " Shown for context; not added to the estimated total."}
      </p>
    </div>
  );
}

function FindingCard({ f }: { f: OptimizationFinding }) {
  const imp = IMPACT[f.impact];
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <Pill tone={imp.tone}>{imp.label}</Pill>
        <span className="font-mono text-xs text-muted">{f.service}</span>
      </div>
      <h3 className="mt-2 text-lg font-semibold text-ink">{f.title}</h3>

      <h4 className="mono-label mb-1.5 mt-4 text-muted">Evidence</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm text-ink-2">
        {f.evidence.map((e) => <li key={e}>{e}</li>)}
      </ul>

      <h4 className="mono-label mb-1.5 mt-4 text-muted">Recommendation (manual)</h4>
      <p className="text-sm text-ink">{f.recommendation}</p>
      {f.estimated_savings ? <SavingBox s={f.estimated_savings} /> : (
        <p className="mt-2 text-xs text-muted">No saving is estimated for this finding.</p>
      )}

      {f.risks.length > 0 && (
        <>
          <h4 className="mono-label mb-1.5 mt-4 flex items-center gap-1.5 text-muted">
            <TriangleAlert className="size-3.5" aria-hidden /> Risks before you change anything
          </h4>
          <ul className="list-disc space-y-1 pl-5 text-sm text-ink-2">
            {f.risks.map((r) => <li key={r}>{r}</li>)}
          </ul>
        </>
      )}

      {f.links.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 border-t border-line pt-3">
          {f.links.map((l) => (
            <Link key={l.href} href={l.href} className="text-sm font-semibold text-accent hover:underline">{l.label} →</Link>
          ))}
        </div>
      )}
    </Card>
  );
}

function Checks({ checks }: { checks: OptimizationCheck[] }) {
  if (!checks.length) return null;
  return (
    <Card title={`Checked, nothing to recommend · ${checks.length}`} icon={ListChecks}>
      <p className="mb-3 text-xs text-muted">Every rule that ran without producing a recommendation, and why. A rule that could not run says so.</p>
      <ul className="divide-y divide-line text-sm">
        {checks.map((c, i) => (
          <li key={`${c.service}-${c.kind}-${i}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-2">
            <span className={cx("text-xs font-semibold", c.outcome === "no_finding" ? "text-ok" : "text-muted")}>{OUTCOME[c.outcome]}</span>
            <span className="font-mono text-xs text-muted">{c.service === "all" ? "all services" : c.service}</span>
            <span className="min-w-0 basis-full text-ink-2">{c.detail}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Usage({ d }: { d: Optimization }) {
  return (
    <Card title="Usage against allocation" icon={Gauge} action={<span>{WINDOW_LABEL[d.window_min]}</span>}>
      {!d.services.length ? <p className="text-sm text-ink-2">No roll-ups in this window yet.</p> : (
        <ul className="space-y-5">
          {d.services.map((s) => <ServiceRow key={s.service} s={s} />)}
        </ul>
      )}
    </Card>
  );
}

function ServiceRow({ s }: { s: ServiceUsage }) {
  const alloc = s.allocation.memory_mb;
  const w = (v: number | undefined) => (alloc && v != null ? `${Math.min(100, (v / alloc) * 100)}%` : "0%");
  return (
    <li>
      <p className="font-mono text-sm font-semibold text-ink">{s.service}</p>
      <p className="text-xs text-muted">
        {s.minutes.toLocaleString()} minutes of data ({Math.round(s.coverage * 100)}% of the window)
      </p>

      <p className="mt-2 flex items-center gap-1.5 text-sm font-semibold text-ink-2">
        <MemoryStick className="size-3.5 text-muted" aria-hidden /> Memory
      </p>
      {alloc ? (
        <div className="mt-1 h-2.5 overflow-hidden rounded-full bg-line" role="img"
          aria-label={`Average ${mb(s.memory_mb?.avg)}, peak ${mb(s.memory_mb?.max)} of a ${mb(alloc)} allocation`}>
          <div className="relative h-full">
            <span className="absolute inset-y-0 left-0 rounded-full bg-accent/35" style={{ width: w(s.memory_mb?.max) }} />
            <span className="absolute inset-y-0 left-0 rounded-full bg-accent" style={{ width: w(s.memory_mb?.avg) }} />
          </div>
        </div>
      ) : null}
      <dl className="mt-1.5 grid grid-cols-3 gap-2 font-mono text-xs">
        <div><dt className="text-muted">average</dt><dd className="text-ink">{mb(s.memory_mb?.avg)}</dd></div>
        <div><dt className="text-muted">peak</dt><dd className="text-ink">{mb(s.memory_mb?.max)}</dd></div>
        <div><dt className="text-muted">allocation</dt><dd className="text-ink">{mb(alloc)}</dd></div>
      </dl>
      <p className="mt-1 text-xs text-muted">Allocation: {s.allocation.source}.</p>

      <p className="mt-3 flex items-center gap-1.5 text-sm font-semibold text-ink-2">
        <Cpu className="size-3.5 text-muted" aria-hidden /> CPU
      </p>
      <dl className="mt-1 grid grid-cols-3 gap-2 font-mono text-xs">
        <div><dt className="text-muted">average</dt><dd className="text-ink">{s.cpu ? `${s.cpu.avg}%` : "—"}</dd></div>
        <div><dt className="text-muted">p95</dt><dd className="text-ink">{s.cpu ? `${s.cpu.p95}%` : "—"}</dd></div>
        <div><dt className="text-muted">peak</dt><dd className="text-ink">{s.cpu ? `${s.cpu.max}%` : "—"}</dd></div>
      </dl>
      <p className="mt-1 text-xs text-muted">CPU allocation: {s.cpu_allocation.cores ?? "—"} ({s.cpu_allocation.note}).</p>
    </li>
  );
}

function Verified({ d }: { d: Optimization }) {
  const v = d.verified;
  return (
    <Card title="Verified savings" icon={BadgeCheck}>
      <p className="text-sm text-ink-2">{d.method.verified}</p>
      {!v.items.length ? (
        <p className="mt-3 rounded-md border border-line bg-panel-2/40 px-3 py-2 text-sm text-ink-2">{v.note}</p>
      ) : (
        <ul className="mt-3 divide-y divide-line text-sm">
          {v.items.map((x) => {
            const st = VERIFIED[x.status];
            const m = money(x.money);
            return (
              <li key={`${x.service}-${x.at}`} className="py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <Pill tone={st.tone}>{st.label}</Pill>
                  <span className="font-mono text-xs text-muted">{x.service}</span>
                </div>
                <p className="mt-1 text-ink">
                  {mb(x.from_mb)} → {mb(x.to_mb)} at {stamp(x.at)}: <b>{mb(x.saved_mb)}</b> less{m ? ` (≈ ${m})` : ""}
                </p>
                <p className="mt-0.5 text-xs text-muted">
                  {x.minutes_measured} min measured at the new size
                  {x.peak_memory_percent != null && `, peak ${Math.round(x.peak_memory_percent)}% of it`}
                  {x.memory_incidents.length ? `; memory incidents since: ${x.memory_incidents.join(", ")}` : ""}.
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

function Method({ d }: { d: Optimization }) {
  return (
    <Card title="How this is worked out" icon={ShieldAlert}>
      <dl className="space-y-2.5 text-sm">
        <div><dt className="font-semibold">Estimated savings</dt><dd className="text-ink-2">{d.method.estimated}</dd></div>
        <div><dt className="font-semibold">Pricing</dt><dd className="text-ink-2">{d.pricing.note}</dd></div>
        <div>
          <dt className="font-semibold">Thresholds</dt>
          <dd className="text-ink-2">CPU {d.thresholds.cpu_percent}%, memory {d.thresholds.memory_percent}% (from Settings).</dd>
        </div>
      </dl>
      <h3 className="mono-label mb-2 mt-4 text-muted">Rules</h3>
      <ul className="divide-y divide-line text-sm">
        {d.method.rules.map((r) => (
          <li key={r.kind} className="py-2">
            <p className="font-semibold">{r.label}</p>
            <p className="mt-0.5 text-xs text-muted">{r.rule}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}
