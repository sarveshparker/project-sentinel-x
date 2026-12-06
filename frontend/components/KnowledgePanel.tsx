"use client";

import { BookMarked } from "lucide-react";
import Link from "next/link";
import { usePoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { SimilarRow, SuggestionCard } from "./knowledge";
import { Card, ErrorNote, Skeleton } from "./ui";

/** "Seen before": the most similar incidents and suggestions re-checked against now. Read-only; it links to Knowledge. */
export function KnowledgePanel({ id }: { id: number }) {
  const r = usePoll(() => api.knowledgeSimilar(id), 10000, [id]);
  const d = r.data?.incident.id === id ? r.data : null;
  return (
    <Card title="Seen before" icon={BookMarked}
      action={<Link href={`/knowledge?id=${id}`} className="font-semibold text-accent hover:underline">Open in Knowledge →</Link>}>
      {r.error && !d ? <ErrorNote>{r.error}</ErrorNote> : !d ? <Skeleton className="h-32" /> : (
        <div className="space-y-3">
          {d.similar.length ? (
            <ul className="space-y-2">{d.similar.slice(0, 3).map((s) => <SimilarRow key={s.id} r={s} showFactors={false} />)}</ul>
          ) : <p className="text-sm text-ink-2">No similar incident recorded.</p>}
          {d.suggestions.filter((s) => s.executable).slice(0, 2).map((s) => <SuggestionCard key={s.action} s={s} compact />)}
          <p className="text-xs text-muted">{d.method.caveat}</p>
        </div>
      )}
    </Card>
  );
}
