"use client";

import { ShieldAlert } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Card, cx, Empty, ErrorNote, IncidentStatusBadge, PageHeader, SeverityBadge } from "@/components/ui";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { humanize, stamp } from "@/lib/format";

const FILTERS = ["active", "resolved", "all"] as const;

export default function IncidentsPage() {
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("all");
  const { data, error } = useSharedPoll(`incidents:${filter}:100`, () => api.incidents(filter, 100), 2500);
  const router = useRouter();

  return (
    <>
      <PageHeader
        n={3} title="Incident Management"
        subtitle="Every anomaly Sentinel confirmed. Related signals are correlated into one incident, never duplicated."
        actions={
          <div className="flex rounded-lg border border-line p-0.5" role="tablist">
            {FILTERS.map((f) => (
              <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)}
                className={cx("rounded-md px-3 py-1 text-sm capitalize", filter === f ? "bg-accent/15 text-ink" : "text-muted hover:text-ink")}>
                {f}
              </button>
            ))}
          </div>
        }
      />
      {error && <div className="mb-4"><ErrorNote>{error}</ErrorNote></div>}
      <Card title={`${data?.incidents.length ?? 0} incidents`} icon={ShieldAlert}>
        {data && !data.incidents.length ? (
          <Empty title="No incidents in this view">Use &quot;Simulate failure&quot; on the Command Center to trigger one.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-muted">
                <tr className="border-b border-line">
                  {["Incident", "Title", "Severity", "Detected", "Service", "Status", "Root cause", "Recovery"].map((h) => (
                    <th key={h} className="px-2 py-2 font-medium">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data?.incidents.map((i) => (
                  <tr key={i.id} tabIndex={0} onClick={() => router.push(`/incidents/${i.id}`)}
                    onKeyDown={(e) => e.key === "Enter" && router.push(`/incidents/${i.id}`)}
                    className="cursor-pointer border-b border-line/60 align-top last:border-0 hover:bg-panel-2/50 focus:bg-panel-2/60 focus:outline-none">
                    <td className="px-2 py-3 font-mono text-accent">{i.code}</td>
                    <td className="px-2 py-3 font-medium">{i.title}</td>
                    <td className="px-2 py-3"><SeverityBadge severity={i.severity} /></td>
                    <td className="whitespace-nowrap px-2 py-3 text-xs text-ink-2">{stamp(i.detected_at)}</td>
                    <td className="px-2 py-3 font-mono text-xs">{i.service}</td>
                    <td className="px-2 py-3"><IncidentStatusBadge status={i.status} /></td>
                    <td className="max-w-xs px-2 py-3 text-xs text-ink-2">
                      {i.root_cause ?? <span className="text-muted">pending investigation</span>}
                      {i.diagnosis_engine && <div className="mt-1 text-[11px] text-muted">{i.diagnosis_engine === "rule-based" ? "rule-based fallback" : i.diagnosis_engine}</div>}
                    </td>
                    <td className="px-2 py-3 text-xs capitalize text-ink-2">{humanize(i.recovery_status)}{i.attempts > 1 && <div className="text-muted">{i.attempts} attempts</div>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
