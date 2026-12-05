import { Suspense } from "react";
import { Skeleton } from "@/components/ui";
import { IncidentDetailClient } from "./IncidentDetailClient";

// The incident id is runtime data (no generateStaticParams), so param access sits inside Suspense.
export default function IncidentPage() {
  return (
    <Suspense fallback={<Skeleton className="h-96" />}>
      <IncidentDetailClient />
    </Suspense>
  );
}
