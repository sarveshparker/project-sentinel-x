import { Bot, Cpu, Server, User } from "lucide-react";
import Link from "next/link";
import { clock } from "@/lib/format";
import type { TimelineEvent } from "@/lib/types";
import { cx } from "./ui";

const ACTOR = {
  system: { icon: Server, cls: "text-ink-2 bg-panel-2" },
  ai: { icon: Bot, cls: "text-cyan bg-cyan/10" },
  operator: { icon: User, cls: "text-teal bg-teal/10" },
  agent: { icon: Cpu, cls: "text-blue bg-blue/10" },
};

const BAD = new Set(["recovery_failed", "verification_failed", "investigation_failed", "recovery_denied", "agent_offline"]);
const GOOD = new Set(["recovered", "auto_resolved", "agent_connected"]);

export function Timeline({ events, showIncident }: { events: TimelineEvent[]; showIncident?: boolean }) {
  if (!events.length) return <p className="py-6 text-center text-sm text-muted">No events yet.</p>;
  return (
    <ol className="relative space-y-3">
      {events.map((e) => {
        const a = ACTOR[e.actor] ?? ACTOR.system;
        const Icon = a.icon;
        return (
          <li key={e.id} className="flex gap-3">
            <span className={cx("mt-0.5 grid size-7 shrink-0 place-items-center rounded-full", a.cls)} title={e.actor}>
              <Icon className="size-3.5" aria-hidden />
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted">
                <time className="font-mono">{clock(e.ts)}</time>
                <span className="uppercase tracking-wide">{e.actor}</span>
                {showIncident && e.incident_id && (
                  <Link href={`/incidents/${e.incident_id}`} className="font-mono text-cyan hover:underline">
                    INC-{String(e.incident_id).padStart(4, "0")}
                  </Link>
                )}
              </div>
              <p className={cx("mt-0.5 text-sm leading-snug", BAD.has(e.kind) ? "text-crit" : GOOD.has(e.kind) ? "text-ok" : "text-ink-2")}>
                {e.message}
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
