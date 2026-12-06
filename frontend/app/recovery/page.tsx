"use client";

import { Lock, ScrollText } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";
import { OpStatus } from "@/components/incident";
import { IncidentPicker } from "@/components/IncidentPicker";
import { IncidentWorkspace } from "@/components/IncidentWorkspace";
import { Card, Empty, ErrorNote, PageHeader, Pill, Skeleton } from "@/components/ui";
import { useOperator } from "@/hooks/useOperator";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ACTION_LABEL, stamp } from "@/lib/format";

export default function RecoveryPage() {
  const ops = useSharedPoll("operations:15", () => api.operations(15), 3000);
  const op = useOperator();
  return (
    <>
      <PageHeader
        n={5} title="Recovery Centre"
        subtitle="Human-approved, allowlisted, verified recovery. The AI recommends; an operator approves; the local agent executes; CODE HIRA verifies."
      />
      <Suspense fallback={<Skeleton className="h-96" />}>
        <IncidentPicker
          prefer={(i) => ["awaiting_approval", "recovery_failed", "recovering", "verifying"].includes(i.status)}
          emptyTitle="No incidents need recovery"
        >
          {(id) => <IncidentWorkspace key={id} id={id} view="recovery" />}
        </IncidentPicker>
      </Suspense>

      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <Card title="Executed operations" icon={ScrollText}>
          {!ops.data?.operations.length ? <Empty title="No operations yet" /> : (
            <ul className="divide-y divide-line">
              {ops.data.operations.map((o) => (
                <li key={o.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                  <span className="font-mono text-xs text-muted">#{o.id}</span>
                  <span className="flex-1">
                    {ACTION_LABEL[o.action] ?? o.action}
                    {o.action === "inject_failure" && <span className="text-muted"> ({String(o.params.scenario)})</span>}
                    {typeof o.params.version === "string" && (
                      <span className="text-muted"> ({String(o.params.from_version ?? "?")} → {o.params.version})</span>
                    )}
                    {o.incident_id && (
                      <Link href={`/incidents/${o.incident_id}`} className="ml-2 font-mono text-xs font-semibold text-accent hover:underline">
                        INC-{String(o.incident_id).padStart(4, "0")}
                      </Link>
                    )}
                  </span>
                  <span className="text-xs text-muted">{o.requested_by} · {stamp(o.queued_at)}</span>
                  <OpStatus status={o.status} />
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Security audit log" icon={Lock}>
          {op ? <AuditLog /> : <Empty title="Sign in to view the audit log">The audit log is visible to operators only.</Empty>}
        </Card>
      </div>
    </>
  );
}

/** Only mounted while signed in: the audit API requires the operator key (SEC-002). */
function AuditLog() {
  const audit = useSharedPoll("audit:15", () => api.audit(15), 3000);
  if (audit.error && !audit.data) return <ErrorNote>{audit.error}</ErrorNote>;
  return !audit.data?.entries.length ? <Empty title="No audit entries" /> : (
    <ul className="divide-y divide-line">
      {audit.data.entries.map((a) => (
        <li key={a.id} className="py-2 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Pill tone={a.outcome === "denied" || a.outcome === "failed" ? "crit" : "ok"}>{a.outcome}</Pill>
            <span className="font-mono text-xs">{a.action}</span>
            <span className="text-xs text-ink-2">{a.target}</span>
            <span className="ml-auto text-xs text-muted">{stamp(a.ts)}</span>
          </div>
          <div className="mt-0.5 text-xs text-muted">{a.actor}{a.detail ? ` · ${a.detail}` : ""}</div>
        </li>
      ))}
    </ul>
  );
}
