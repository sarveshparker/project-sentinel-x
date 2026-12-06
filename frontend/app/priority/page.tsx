"use client";

import { ArrowRight, Calculator, Footprints, ListOrdered, MessagesSquare, Siren } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Card, cx, Empty, ErrorNote, IncidentStatusBadge, PageHeader, Pill, SeverityBadge, StatusBadge } from "@/components/ui";
import { usePoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { stamp } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { PriorityClass, PriorityQueue, PriorityRow } from "@/lib/types";

const CLASS_TONE: Record<PriorityClass, Parameters<typeof Pill>[0]["tone"]> = { P1: "crit", P2: "high", P3: "warn", P4: "idle" };
const CLASS_RING: Record<PriorityClass, string> = {
  P1: "border-crit text-crit",
  P2: "border-high text-high",
  P3: "border-marigold text-ink",
  P4: "border-line-strong text-muted",
};

export default function PriorityPage() {
  const [scope, setScope] = useState<"active" | "all">("active");
  const q = usePoll(() => api.priority(scope, 20), 4000, [scope]);
  const d = q.data?.scope === scope ? q.data : null;

  return (
    <>
      <PageHeader
        n={sectionOf("/priority")}
        title="Priority"
        subtitle="Which incident to handle first, and why. Every score is computed by the backend from recorded facts with fixed, published weights, so the same facts always give the same score. Nothing here acts on the system."
      />

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="Which incidents" className="inline-flex rounded-md border border-line bg-panel p-1">
          {(["active", "all"] as const).map((s) => (
            <button
              key={s}
              role="tab"
              aria-selected={scope === s}
              onClick={() => setScope(s)}
              className={cx("rounded px-3 py-1.5 text-sm font-semibold", scope === s ? "bg-ink text-white" : "text-ink-2 hover:text-ink")}
            >
              {s === "active" ? "Active queue" : "Recent, all statuses"}
            </button>
          ))}
        </div>
        <span className="text-xs text-muted">
          {d ? `Model ${d.model} · computed ${stamp(d.computed_at)}` : "loading"}
        </span>
        <Link href="/copilot" className="ml-auto inline-flex items-center gap-1.5 text-sm font-semibold text-accent hover:underline">
          <MessagesSquare className="size-4" aria-hidden /> Ask the Copilot to explain a score
        </Link>
      </div>

      {q.error && !d && <div className="mb-6"><ErrorNote>{q.error}</ErrorNote></div>}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
        <section aria-label="Ranked incidents" className="space-y-6">
          {!d ? <Card><Empty title="Loading…" /></Card> : !d.incidents.length ? (
            <Card>
              <Empty icon={Siren} title={scope === "active" ? "No active incidents" : "No incidents recorded yet"}>
                {scope === "active" ? "Nothing to triage right now. When CODE HIRA opens an incident it is scored and ranked here." : "Incidents appear here once CODE HIRA detects one."}
              </Empty>
            </Card>
          ) : d.incidents.map((r) => <IncidentPriority key={r.incident.id} r={r} />)}
        </section>
        <aside className="space-y-6">{d && <Model d={d} />}</aside>
      </div>
    </>
  );
}

function IncidentPriority({ r }: { r: PriorityRow }) {
  const active = !["recovered", "auto_resolved"].includes(r.incident.status);
  return (
    <Card tone={r.class === "P1" && active ? "crit" : undefined}>
      <div className="flex flex-wrap items-start gap-4">
        <div className={cx("grid size-20 shrink-0 place-items-center rounded-full border-4 bg-panel", CLASS_RING[r.class])} aria-label={`Score ${r.score} of 100`}>
          <span className="metric text-3xl font-semibold leading-none">{r.score}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="mono-label text-muted">#{r.rank}</span>
            <Pill tone={CLASS_TONE[r.class]}>{r.class} · {r.class_label}</Pill>
            <IncidentStatusBadge status={r.incident.status} />
            <SeverityBadge severity={r.incident.severity} />
          </div>
          <h2 className="mt-2 text-xl font-extrabold tracking-[-0.01em]">
            <Link href={`/incidents/${r.incident.id}`} className="hover:underline">{r.incident.code}</Link>
            <span className="font-semibold text-ink-2"> · {r.incident.title}</span>
          </h2>
          <p className="mt-1 text-xs text-muted">{r.incident.service} · detected {stamp(r.incident.detected_at)} · open {r.facts.minutes_open} min</p>
        </div>
      </div>

      <div className="mt-4 rounded-md border border-line border-l-4 border-l-accent bg-panel-2 px-4 py-3 text-sm">
        <p className="mono-label mb-1 text-muted">Recommended response</p>
        <p className="text-ink">{r.recommended_response}</p>
        {active && (
          <Link href={`/recovery?id=${r.incident.id}`} className="mt-2 inline-flex items-center gap-1 text-sm font-semibold text-accent hover:underline">
            Open in Recovery Centre <ArrowRight className="size-4" aria-hidden />
          </Link>
        )}
      </div>

      <h3 className="mono-label mb-2 mt-5 text-muted">Why this score</h3>
      <ul className="space-y-2.5">
        {r.factors.map((f) => (
          <li key={f.key} className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_3.5rem] items-center gap-x-3 gap-y-1 text-sm max-sm:grid-cols-[minmax(0,1fr)_3.5rem]">
            <span className="font-semibold text-ink-2">{f.label}</span>
            <span className="h-2 overflow-hidden rounded-full bg-line max-sm:order-3 max-sm:col-span-2" aria-hidden>
              <span className="block h-full rounded-full bg-accent" style={{ width: `${(f.points / f.max) * 100}%` }} />
            </span>
            <span className="text-right font-mono text-xs">{f.points}/{f.max}</span>
            <span className="col-span-full text-xs text-muted sm:col-start-2">{f.reason}</span>
          </li>
        ))}
      </ul>

      <div className="mt-5 grid gap-5 md:grid-cols-2">
        <div>
          <h3 className="mono-label mb-2 text-muted">Affected components</h3>
          {r.affected_services.length ? (
            <div className="flex flex-wrap gap-1.5">
              {r.affected_services.map((s) => (
                <Link key={s} href="/impact" className="rounded border border-line bg-panel px-2 py-0.5 font-mono text-xs hover:border-accent">{s}</Link>
              ))}
            </div>
          ) : <p className="text-sm text-muted">—</p>}
          <p className="mt-1 text-[11px] text-muted">From {r.facts.affected_source}.</p>
        </div>
        <div>
          <h3 className="mono-label mb-2 flex items-center gap-1.5 text-muted"><Footprints className="size-3.5" aria-hidden /> Investigation order</h3>
          {r.investigation_order.steps.length ? (
            <ol className="space-y-2 text-sm">
              {r.investigation_order.steps.map((s, i) => (
                <li key={s.id} className="flex gap-2">
                  <span className="font-mono text-xs text-muted">{i + 1}.</span>
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-1.5">
                      <b>{s.label}</b> <StatusBadge status={s.status} />
                      <span className="text-[11px] uppercase tracking-wide text-muted">{s.role}</span>
                    </span>
                    <span className="block text-xs text-muted">{s.why}</span>
                  </span>
                </li>
              ))}
            </ol>
          ) : null}
          <p className="mt-1 text-xs text-muted">{r.investigation_order.note}</p>
        </div>
      </div>
    </Card>
  );
}

function Model({ d }: { d: PriorityQueue }) {
  return (
    <Card title="How the score works" icon={Calculator} action={<span>{d.model}</span>}>
      <p className="text-sm text-ink-2">Six factors, 100 points in total. Missing facts score 0 and say so; nothing is estimated.</p>
      <ul className="mt-3 divide-y divide-line text-sm">
        {d.weights.map((w) => (
          <li key={w.key} className="py-2">
            <div className="flex items-baseline justify-between gap-3">
              <span className="font-semibold">{w.label}</span>
              <span className="font-mono text-xs text-muted">max {w.max}</span>
            </div>
            <p className="mt-0.5 text-xs text-muted">{w.rule}</p>
          </li>
        ))}
      </ul>
      <h3 className="mono-label mb-2 mt-4 flex items-center gap-1.5 text-muted"><ListOrdered className="size-3.5" aria-hidden /> Classes</h3>
      <ul className="space-y-1.5 text-sm">
        {d.classes.map((c) => (
          <li key={c.class} className="flex items-center gap-2">
            <Pill tone={CLASS_TONE[c.class]}>{c.class}</Pill>
            <span className="text-ink-2">{c.label}</span>
            <span className="ml-auto font-mono text-xs text-muted">score ≥ {c.min_score}</span>
          </li>
        ))}
      </ul>
      <p className="mt-4 text-xs text-muted">
        Ties are broken by severity, then the older incident first. The Copilot can explain a score but cannot change it,
        and a score never replaces the approval required for any recovery action.
      </p>
    </Card>
  );
}
