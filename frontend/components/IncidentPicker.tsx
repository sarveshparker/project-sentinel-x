"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import type { IncidentSummary } from "@/lib/types";
import { Card, cx, Empty, IncidentStatusBadge } from "./ui";

/** Lists incidents on the left; the selected id lives in ?id= so views are linkable. */
export function IncidentPicker({
  prefer,
  emptyTitle,
  children,
}: {
  prefer: (i: IncidentSummary) => boolean;
  emptyTitle: string;
  children: (id: number) => ReactNode;
}) {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const { data } = useSharedPoll("incidents:all:30", () => api.incidents("all", 30), 3000);
  const list = data?.incidents ?? [];
  const fromUrl = Number(params.get("id"));
  const selected = fromUrl || (list.find(prefer) ?? list[0])?.id;

  if (data && !list.length) return <Card><Empty title={emptyTitle}>Run a simulation in the Failure Injection Lab to see CODE HIRA in action.</Empty></Card>;

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-[260px_minmax(0,1fr)]">
      <nav aria-label="Incidents" className="space-y-1.5 lg:sticky lg:top-20 lg:self-start">
        {list.map((i) => (
          <button key={i.id} onClick={() => router.replace(`${path}?id=${i.id}`, { scroll: false })}
            className={cx("w-full rounded-lg border px-3 py-2 text-left transition-colors",
              i.id === selected ? "border-accent bg-accent/[0.06] shadow-[inset_3px_0_0_#16734a]" : "border-line bg-panel hover:border-line-strong")}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs text-muted">{i.code}</span>
              <IncidentStatusBadge status={i.status} />
            </div>
            <div className="mt-1 truncate text-sm font-semibold">{i.title}</div>
          </button>
        ))}
      </nav>
      <div className="min-w-0">{selected ? children(selected) : null}</div>
    </div>
  );
}
