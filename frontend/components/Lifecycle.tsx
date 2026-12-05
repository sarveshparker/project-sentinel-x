import { Check, X } from "lucide-react";
import type { IncidentDetail } from "@/lib/types";
import { cx } from "./ui";

const STEPS = ["Detect", "Investigate", "Diagnose", "Recommend", "Approve", "Execute", "Verify", "Record"] as const;

/** DETECT → INVESTIGATE → DIAGNOSE → RECOMMEND → APPROVE → EXECUTE → VERIFY → RECORD, derived from real state. */
export function Lifecycle({ inc }: { inc: IncidentDetail }) {
  const op = inc.operations.at(-1);
  const ver = inc.verifications.at(-1);
  const diag = inc.diagnosis;
  const approved = inc.approvals.some((a) => a.decision === "approved");
  const done: Record<(typeof STEPS)[number], boolean> = {
    Detect: true,
    Investigate: !!diag,
    Diagnose: !!diag,
    Recommend: !!diag,
    Approve: approved,
    Execute: op?.status === "succeeded",
    Verify: ver?.status === "passed",
    Record: inc.status === "recovered",
  };
  const failed: Partial<Record<(typeof STEPS)[number], boolean>> = {
    Execute: op?.status === "failed" || op?.status === "timed_out",
    Verify: ver?.status === "failed",
    Approve: inc.status === "rejected",
  };
  const active: Partial<Record<(typeof STEPS)[number], boolean>> = {
    Investigate: inc.status === "investigating",
    Approve: inc.status === "awaiting_approval",
    Execute: inc.status === "recovering",
    Verify: inc.status === "verifying",
  };

  return (
    <ol className="grid grid-cols-4 gap-2 sm:grid-cols-8" aria-label="Incident lifecycle">
      {STEPS.map((s, i) => {
        const isDone = done[s] && !failed[s];
        const isFail = failed[s];
        const isActive = active[s] && !isDone;
        return (
          <li key={s} className="flex flex-col items-center gap-1.5 text-center">
            <span
              className={cx(
                "grid size-8 place-items-center rounded-full border font-mono text-xs font-semibold",
                isFail && "border-crit bg-crit text-on-crit",
                isDone && "border-ok bg-ok text-white",
                isActive && "pulse-dot border-marigold bg-marigold/30 text-ink",
                !isFail && !isDone && !isActive && "border-line-strong bg-panel text-muted",
              )}
            >
              {isFail ? <X className="size-4" aria-label="failed" /> : isDone ? <Check className="size-4" aria-label="done" /> : i + 1}
            </span>
            <span className={cx("text-[11px] font-medium uppercase tracking-wide", isDone ? "text-ink-2" : isActive ? "text-warn" : isFail ? "text-crit" : "text-muted")}>
              {s}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
