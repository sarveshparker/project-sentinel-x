"use client";

import { Suspense } from "react";
import { IncidentPicker } from "@/components/IncidentPicker";
import { IncidentWorkspace } from "@/components/IncidentWorkspace";
import { PageHeader, Skeleton } from "@/components/ui";

export default function InvestigationPage() {
  return (
    <>
      <PageHeader
        n={4} title="AI Investigation"
        subtitle="Evidence-based root-cause analysis. Every claim cites real metrics or logs, and the output is checked before anyone can act on it."
      />
      <Suspense fallback={<Skeleton className="h-96" />}>
        <IncidentPicker prefer={(i) => i.status !== "recovered" && i.status !== "auto_resolved"} emptyTitle="Nothing to investigate yet">
          {(id) => <IncidentWorkspace key={id} id={id} view="investigation" />}
        </IncidentPicker>
      </Suspense>
    </>
  );
}
