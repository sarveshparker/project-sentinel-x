"use client";

import { Server } from "lucide-react";
import { Card, ErrorNote, PageHeader, Skeleton, StatusBadge } from "@/components/ui";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ago, duration, mb, ms, pct, ratio } from "@/lib/format";

export default function ServicesPage() {
  const { data, error, loading } = useSharedPoll("services", api.services, 2500);
  return (
    <>
      <PageHeader n={2} title="Services" subtitle="Health and resource usage of every component Sentinel observes. All values are measured live." />
      {error && <div className="mb-4"><ErrorNote>{error}</ErrorNote></div>}
      <Card title="Service inventory" icon={Server}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-sm">
            <caption className="sr-only">Monitored services with health, resource usage and last health check</caption>
            <thead className="text-left text-xs uppercase tracking-wide text-muted">
              <tr className="border-b border-line">
                {["Service", "Health", "CPU", "Memory", "p95 response", "Error rate", "Availability", "Uptime", "Last health check"].map((h) => (
                  <th key={h} scope="col" className="px-2 py-2 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading && !data && (
                <tr><td colSpan={9}><Skeleton className="my-2 h-24" /></td></tr>
              )}
              {data?.services.map((s) => (
                <tr key={s.name} className="border-b border-line/60 align-top last:border-0">
                  <td className="px-2 py-3">
                    <div className="font-medium text-ink">{s.name}</div>
                    <div className="text-xs text-muted">{s.kind}{s.container ? ` · ${s.container}` : ""}{s.executor ? ` · executor: ${s.executor}` : ""}</div>
                    <div className="mt-1 max-w-xs text-xs text-ink-2">{s.detail}</div>
                    {s.sources && Object.keys(s.sources).length > 0 && (
                      <div className="mt-1 text-[11px] text-muted">sources: {Object.entries(s.sources).map(([k, v]) => `${k}=${v}`).join(", ")}</div>
                    )}
                  </td>
                  <td className="px-2 py-3"><StatusBadge status={s.status} /></td>
                  <td className="px-2 py-3 font-mono">{pct(s.cpu_percent)}</td>
                  <td className="px-2 py-3 font-mono">{mb(s.memory_mb)}<div className="text-xs text-muted">{pct(s.memory_percent)}</div></td>
                  <td className="px-2 py-3 font-mono">{ms(s.latency_p95_ms)}</td>
                  <td className="px-2 py-3 font-mono">{ratio(s.error_rate)}</td>
                  <td className="px-2 py-3 font-mono">{ratio(s.availability, 2)}</td>
                  <td className="px-2 py-3 font-mono">{duration(s.uptime_s)}</td>
                  <td className="px-2 py-3 text-xs text-muted">{ago(s.last_check)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-xs text-muted">
          A dash (—) means the metric does not apply to that component or has not been measured. Sentinel never fills gaps with made-up values.
        </p>
      </Card>
    </>
  );
}
