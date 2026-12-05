"use client";

import { useParams } from "next/navigation";
import { IncidentWorkspace } from "@/components/IncidentWorkspace";
import { ErrorNote } from "@/components/ui";

export function IncidentDetailClient() {
  const { id } = useParams<{ id: string }>();
  const n = Number(id);
  if (!Number.isInteger(n) || n < 1) return <ErrorNote>Invalid incident id.</ErrorNote>;
  return <IncidentWorkspace id={n} view="full" />;
}
