"use client";

import { ArrowLeft, ListOrdered } from "lucide-react";
import Link from "next/link";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import {
  DiagnosisHistory,
  DiagnosisPanel,
  EvaluationPanel,
  EvidencePanel,
  IncidentHeader,
  RecoveryPanel,
  VerificationPanel,
} from "./incident";
import { KnowledgePanel } from "./KnowledgePanel";
import { Lifecycle } from "./Lifecycle";
import { Timeline } from "./Timeline";
import { Card, ErrorNote, Skeleton } from "./ui";

/** Full incident view: lifecycle, diagnosis, evidence, recovery, verification, timeline. */
export function IncidentWorkspace({ id, view = "full" }: { id: number; view?: "full" | "investigation" | "recovery" }) {
  const inc = useSharedPoll(`incident:${id}`, () => api.incident(id), 2000);
  const tl = useSharedPoll(`timeline:${id}`, () => api.timeline(id), 2500);
  const refresh = () => {
    inc.refresh();
    tl.refresh();
  };

  if (inc.error && !inc.data) return <ErrorNote>{inc.error}</ErrorNote>;
  if (!inc.data) return <Skeleton className="h-96" />;
  const i = inc.data;

  return (
    <div className="space-y-6">
      <IncidentHeader inc={i} />
      <Card><Lifecycle inc={i} /></Card>

      {view !== "recovery" && (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
          <DiagnosisPanel inc={i} />
          <div className="space-y-6">
            <EvaluationPanel inc={i} />
            {view === "full" && <RecoveryPanel inc={i} onChange={refresh} />}
            {view === "full" && <KnowledgePanel id={i.id} />}
            <DiagnosisHistory inc={i} />
          </div>
        </div>
      )}

      {view === "recovery" && (
        <div className="grid gap-6 xl:grid-cols-2">
          <RecoveryPanel inc={i} onChange={refresh} />
          <DiagnosisPanel inc={i} />
          <KnowledgePanel id={i.id} />
        </div>
      )}

      {view !== "investigation" && <VerificationPanel inc={i} />}
      {view !== "recovery" && <EvidencePanel inc={i} />}

      <Card title="Incident timeline" icon={ListOrdered}
        action={<Link href={`/replay?id=${i.id}`} className="font-semibold text-accent hover:underline">Replay step by step →</Link>}>
        <Timeline events={tl.data?.events ?? []} />
      </Card>
      {view === "full" && (
        <Link href="/incidents" className="inline-flex items-center gap-1 text-sm text-accent hover:underline">
          <ArrowLeft className="size-4" aria-hidden /> Back to incidents
        </Link>
      )}
    </div>
  );
}
