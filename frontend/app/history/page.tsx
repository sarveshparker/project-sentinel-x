"use client";

import { ChevronDown, History } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { EngineBadge, OpStatus } from "@/components/incident";
import { Timeline } from "@/components/Timeline";
import { Card, Empty, ErrorNote, IncidentStatusBadge, PageHeader, SeverityBadge, Stat, cx } from "@/components/ui";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ACTION_LABEL, duration, humanize, stamp } from "@/lib/format";

export default function HistoryPage() {
  const { data, error } = useSharedPoll("incidents:resolved:200", () => api.incidents("resolved", 200), 5000);
  const all = useSharedPoll("incidents:all:500", () => api.incidents("all", 500), 5000);
  const [open, setOpen] = useState<number | null>(null);
  const list = data?.incidents ?? [];
  const everything = all.data?.incidents ?? [];
  const recovered = everything.filter((i) => i.status === "recovered");
  const failedAttempts = everything.reduce((n, i) => n + Math.max(0, i.attempts - (i.status === "recovered" ? 1 : 0)), 0);
  const avg = recovered.length ? recovered.reduce((s, i) => s + (i.recovery_duration_s ?? 0), 0) / recovered.length : null;

  return (
    <>
      <PageHeader n={6} title="Incident History" subtitle="The operational knowledge base. Past diagnoses and outcomes are fed back into new investigations." />
      {error && <div className="mb-4"><ErrorNote>{error}</ErrorNote></div>}
      <div className="mb-12 grid grid-cols-2 gap-x-6 gap-y-6 md:grid-cols-4">
        <Stat label="Total incidents" value={everything.length} />
        <Stat label="Recovered (verified)" value={recovered.length} tone="ok" />
        <Stat label="Failed recovery attempts" value={failedAttempts} tone={failedAttempts ? "warn" : "idle"} />
        <Stat label="Avg recovery time" value={duration(avg)} sub="detection → verified" />
      </div>
      <Card title="Closed incidents" icon={History}>
        {!list.length ? <Empty title="No closed incidents yet" /> : (
          <ul className="divide-y divide-line">
            {list.map((i) => (
              <li key={i.id}>
                <button onClick={() => setOpen(open === i.id ? null : i.id)} aria-expanded={open === i.id}
                  className="flex w-full flex-wrap items-center gap-3 py-3 text-left hover:bg-panel-2/40">
                  <ChevronDown className={cx("size-4 text-muted transition-transform", open === i.id && "rotate-180")} aria-hidden />
                  <span className="font-mono text-xs text-accent">{i.code}</span>
                  <span className="min-w-48 flex-1 text-sm font-medium">{i.title}</span>
                  <SeverityBadge severity={i.severity} />
                  <span className="w-36 text-xs text-ink-2">{humanize(i.root_cause_category)}</span>
                  <span className="w-20 font-mono text-xs">{duration(i.recovery_duration_s)}</span>
                  <IncidentStatusBadge status={i.status} />
                </button>
                {open === i.id && <HistoryDetail id={i.id} />}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

function HistoryDetail({ id }: { id: number }) {
  const inc = useSharedPoll(`incident:${id}`, () => api.incident(id), 15000);
  const tl = useSharedPoll(`timeline:${id}`, () => api.timeline(id), 15000);
  const d = inc.data;
  if (!d) return <div className="pb-4 pl-7 text-sm text-muted">Loading…</div>;
  return (
    <div className="grid gap-5 pb-5 pl-7 lg:grid-cols-2">
      <div className="space-y-3 text-sm">
        <div>
          <h3 className="text-xs uppercase tracking-wide text-muted">Diagnoses</h3>
          {d.diagnoses.map((g) => (
            <div key={g.id} className="mt-2 rounded-lg border border-line p-2.5">
              <div className="flex flex-wrap items-center gap-2"><span className="font-mono text-xs text-muted">run #{g.run}</span><EngineBadge engine={g.engine} reason={g.fallback_reason} /></div>
              <p className="mt-1 text-ink-2">{g.probable_root_cause}</p>
              <p className="mt-1 text-xs text-muted">→ {ACTION_LABEL[g.recommended_action]} · confidence {Math.round(g.evaluation.adjusted_confidence * 100)}%</p>
            </div>
          ))}
        </div>
        <div>
          <h3 className="text-xs uppercase tracking-wide text-muted">Recovery operations</h3>
          {d.operations.length === 0 && <p className="mt-1 text-muted">None. The incident resolved without intervention.</p>}
          {d.operations.map((o) => {
            const v = d.verifications.find((x) => x.operation_id === o.id);
            return (
              <div key={o.id} className="mt-2 flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs text-muted">#{o.id}</span>
                <span>{ACTION_LABEL[o.action]}</span>
                <OpStatus status={o.status} />
                {v && <span className={cx("text-xs", v.status === "passed" ? "text-ok" : "text-crit")}>verification {v.status}</span>}
                <span className="text-xs text-muted">by {o.requested_by} · {stamp(o.queued_at)}</span>
              </div>
            );
          })}
        </div>
        <Link href={`/incidents/${id}`} className="inline-block text-xs text-accent hover:underline">Open full incident →</Link>
      </div>
      <div>
        <h3 className="mb-2 text-xs uppercase tracking-wide text-muted">Timeline</h3>
        <Timeline events={tl.data?.events ?? []} />
      </div>
    </div>
  );
}
