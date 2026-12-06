"use client";

import { AlertTriangle, CheckCircle2, Info, type LucideIcon, XCircle } from "lucide-react";
import Link from "next/link";
import type { SimilarRecord, SimilarityLevel, Suggestion, SuggestionCheck, SuggestionState } from "@/lib/types";
import { cx, Pill } from "./ui";

type Tone = Parameters<typeof Pill>[0]["tone"];

// "Eligible" is never green-for-go: it only means the approval workflow would accept it. Crimson stays reserved for
// real incidents, so a blocked suggestion is shown in the softer "high" tone.
export const STATE_TONE: Record<SuggestionState, Tone> = {
  eligible: "info",
  caution: "warn",
  blocked: "high",
  manual: "idle",
  not_needed: "idle",
};

export const LEVEL_TONE: Record<SimilarityLevel, Tone> = { strong: "info", partial: "warn", weak: "idle" };

const CHECK: Record<SuggestionCheck["result"], { icon: LucideIcon; cls: string; sr: string }> = {
  pass: { icon: CheckCircle2, cls: "text-ok", sr: "passed" },
  fail: { icon: XCircle, cls: "text-high", sr: "failed" },
  warn: { icon: AlertTriangle, cls: "text-warn", sr: "caution" },
  info: { icon: Info, cls: "text-muted", sr: "note" },
};

export function CheckList({ checks }: { checks: SuggestionCheck[] }) {
  return (
    <ul className="space-y-1.5">
      {checks.map((c) => {
        const k = CHECK[c.result];
        return (
          <li key={c.name} className="flex items-start gap-2 text-sm">
            <k.icon className={cx("mt-0.5 size-4 shrink-0", k.cls)} aria-hidden />
            <span className="min-w-0">
              <span className="sr-only">{k.sr}: </span>
              <span className="font-semibold text-ink">{c.name}.</span> <span className="text-ink-2">{c.detail}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function SuggestionCard({ s, compact }: { s: Suggestion; compact?: boolean }) {
  return (
    <article className="rounded-md border border-line bg-panel-2/40 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold text-ink">
          {s.label} <span className="font-mono text-xs font-normal text-muted">{s.action}</span>
        </h3>
        <Pill tone={STATE_TONE[s.state]}>{s.state_label}</Pill>
      </div>
      <p className="mt-1.5 text-sm text-ink-2">
        {s.evidence}
        {[...s.verified, ...s.failed].length > 0 && (
          <span className="ml-1">
            {s.verified.map((e) => (
              <Link key={`v${e.incident_id}`} href={`/knowledge?id=${e.incident_id}`} className="mr-1.5 font-mono text-xs text-accent hover:underline">
                {e.code}✓
              </Link>
            ))}
            {s.failed.map((e) => (
              <Link key={`f${e.incident_id}`} href={`/knowledge?id=${e.incident_id}`} className="mr-1.5 font-mono text-xs text-high hover:underline">
                {e.code}✗
              </Link>
            ))}
          </span>
        )}
      </p>
      {s.runbook && !compact && (
        <p className="mt-1.5 text-sm text-ink-2"><span className="font-semibold text-ink">Runbook:</span> {s.runbook.when} {s.runbook.why}</p>
      )}
      {compact ? (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer text-accent">Checks against current conditions ({s.checks.length})</summary>
          <div className="mt-2"><CheckList checks={s.checks} /></div>
        </details>
      ) : (
        <div className="mt-3 border-t border-line pt-3"><CheckList checks={s.checks} /></div>
      )}
    </article>
  );
}

export function SimilarityBar({ score }: { score: number }) {
  return (
    <span className="inline-flex items-center gap-2" aria-label={`similarity ${score} of 100`}>
      <span className="h-1.5 w-20 overflow-hidden rounded-full bg-panel-2" aria-hidden>
        <span className="block h-full rounded-full bg-accent" style={{ width: `${score}%` }} />
      </span>
      <span className="font-mono text-xs text-ink">{score}</span>
    </span>
  );
}

export function SimilarRow({ r, showFactors = true }: { r: SimilarRecord; showFactors?: boolean }) {
  return (
    <li className="rounded-md border border-line p-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Link href={`/knowledge?id=${r.id}`} className="font-mono text-sm font-semibold text-accent hover:underline">{r.code}</Link>
        <SimilarityBar score={r.similarity.score} />
        <Pill tone={LEVEL_TONE[r.similarity.level]}>{r.similarity.level}</Pill>
      </div>
      <p className="mt-1 text-sm font-semibold text-ink">{r.title}</p>
      <p className="mt-0.5 text-sm text-ink-2">
        {r.category_label} · {r.outcome_label}
        {!r.earlier && <span className="text-muted"> · happened after this one</span>}
      </p>
      {showFactors && (
        <ul className="mt-2 grid gap-x-4 gap-y-0.5 text-xs text-muted sm:grid-cols-2">
          {r.similarity.factors.map((f) => (
            <li key={f.label}>
              <span className="font-mono text-ink">{f.points}/{f.max}</span> {f.label.toLowerCase()}: {f.reason}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
