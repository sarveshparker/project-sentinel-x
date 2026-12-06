"use client";

import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  BookMarked,
  Brain,
  FlaskConical,
  Gauge,
  History,
  LayoutDashboard,
  ListOrdered,
  ListVideo,
  MessagesSquare,
  Network,
  RotateCcw,
  type LucideIcon,
  Settings,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, Suspense } from "react";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { isOn, NAV, NAV_GROUPS } from "@/lib/nav";
import type { IncidentSummary } from "@/lib/types";
import { OperatorControl } from "./OperatorControl";
import { cx } from "./ui";

const ICON: Record<(typeof NAV)[number]["href"], LucideIcon> = {
  "/": LayoutDashboard,
  "/monitoring": Activity,
  "/incidents": ShieldAlert,
  "/investigation": Brain,
  "/recovery": Wrench,
  "/lab": FlaskConical,
  "/history": History,
  "/impact": Network,
  "/copilot": MessagesSquare,
  "/rollback": RotateCcw,
  "/predict": TrendingUp,
  "/priority": ListOrdered,
  "/replay": ListVideo,
  "/knowledge": BookMarked,
  "/optimize": Gauge,
  "/settings": Settings,
};

export function Shell({ children }: { children: ReactNode }) {
  const { data: health, error } = useSharedPoll("health", api.health, 5000);
  const { data: active } = useSharedPoll("incidents:active:20", () => api.incidents("active", 20), 4000);
  const activeList = active?.incidents ?? [];
  const backend = { ok: !error && !!health, label: error ? "Backend unreachable" : health ? `Backend v${health.version}` : "Connecting…" };
  const agent = { ok: !!health?.agent_online, label: health?.agent_online ? "Agent online" : "Agent offline" };

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[256px_minmax(0,1fr)]">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-md focus:bg-accent focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Skip to content
      </a>

      {/* Navigation rail (laptop and up) */}
      <aside className="hidden border-r border-line bg-panel/80 lg:sticky lg:top-0 lg:flex lg:h-screen lg:flex-col">
        <Brand className="px-5 pb-5 pt-6" />
        <div className="min-h-0 flex-1 overflow-y-auto">
          <Suspense fallback={<RailNav path={null} activeCount={activeList.length} />}>
            <ActiveRailNav activeCount={activeList.length} />
          </Suspense>
        </div>
        <div className="mt-auto space-y-3 border-t border-line px-5 py-5">
          <Conn {...backend} />
          <Conn {...agent} />
          <OperatorControl />
        </div>
      </aside>

      <div className="flex min-w-0 flex-col">
        {/* Top bar (mobile and tablet) */}
        <header className="sticky top-0 z-40 border-b border-line bg-panel/95 backdrop-blur lg:hidden">
          <div className="flex items-center justify-between gap-3 px-4 py-3">
            <Brand compact />
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1.5" title={`${backend.label} · ${agent.label}`}>
                <Dot ok={backend.ok} />
                <Dot ok={agent.ok} />
                <span className="sr-only">{backend.label}. {agent.label}.</span>
              </span>
              <OperatorControl />
            </div>
          </div>
          <Suspense fallback={<ChipNav path={null} activeCount={activeList.length} />}>
            <ActiveChipNav activeCount={activeList.length} />
          </Suspense>
        </header>

        <IncidentBanner incidents={activeList} />

        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1480px] flex-1 px-4 pb-16 pt-8 outline-none sm:px-6 lg:px-10 lg:pt-10">
          {children}
        </main>

        <footer className="mx-auto w-full max-w-[1480px] px-4 pb-8 sm:px-6 lg:px-10">
          <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2 border-t border-line pt-5 text-xs text-muted">
            <span className="font-[family-name:var(--font-heading)] font-bold text-ink">
              Detect. <span className="text-accent">Understand.</span> Recover. Verify.
            </span>
            <span>The AI recommends. A human approves. Sentinel verifies.</span>
            <span>Project Sentinel X · TRIVORA 2026</span>
          </div>
        </footer>
      </div>
    </div>
  );
}

function Brand({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <Link href="/" className={cx("group flex items-center gap-3", className)} aria-label="Sentinel X: Command Centre">
      <span className="grid size-9 shrink-0 place-items-center rounded-md bg-accent text-white shadow-[0_2px_0_#105c3c]">
        <ShieldCheck className="size-5" aria-hidden />
      </span>
      <span className="min-w-0">
        <span className="block font-[family-name:var(--font-heading)] text-[17px] font-extrabold leading-none tracking-[-0.02em] text-ink">
          Sentinel <span className="text-accent">X</span>
        </span>
        {!compact && <span className="mt-1 block text-[11px] font-medium text-muted">Autonomous AI-SRE</span>}
      </span>
    </Link>
  );
}

/**
 * Critical incidents are impossible to miss: a crimson bar with white text on every page.
 * Other active incidents get a marigold attention bar.
 */
function IncidentBanner({ incidents }: { incidents: IncidentSummary[] }) {
  if (!incidents.length) return null;
  const crit = incidents.find((i) => i.severity === "critical");
  const lead = crit ?? incidents[0];
  const needsYou = incidents.filter((i) => i.status === "awaiting_approval" || i.status === "recovery_failed").length;
  const more = incidents.length - 1;
  return (
    <div
      role="alert"
      className={cx(
        "border-b px-4 py-2.5 sm:px-6 lg:px-10",
        crit ? "border-crit bg-crit text-on-crit" : "border-marigold/70 bg-marigold/30 text-ink",
      )}
    >
      <div className="mx-auto flex max-w-[1480px] flex-wrap items-center gap-x-4 gap-y-1.5 text-sm">
        <span className="inline-flex items-center gap-2 font-[family-name:var(--font-heading)] font-extrabold uppercase tracking-[0.06em]">
          {crit ? <AlertOctagon className="pulse-dot size-4" aria-hidden /> : <AlertTriangle className="size-4" aria-hidden />}
          {crit ? "Critical incident" : "Active incident"}
        </span>
        <span className="min-w-0 flex-1 truncate">
          <span className="font-mono text-[12.5px]">{lead.code}</span> · {lead.title}
          {more > 0 && <span className={crit ? "text-white/80" : "text-ink-2"}> · +{more} more</span>}
          {needsYou > 0 && <span className="font-semibold"> · {needsYou} awaiting your decision</span>}
        </span>
        <Link
          href={`/investigation?id=${lead.id}`}
          className={cx(
            "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[12.5px] font-bold",
            crit ? "bg-white text-crit hover:bg-white/90" : "bg-ink text-panel hover:bg-ink/85",
          )}
        >
          Investigate <ArrowRight className="size-3.5" aria-hidden />
        </Link>
      </div>
    </div>
  );
}

// usePathname() is runtime data on dynamic routes, so it is isolated behind Suspense.
function ActiveRailNav({ activeCount }: { activeCount: number }) {
  return <RailNav path={usePathname()} activeCount={activeCount} />;
}
function ActiveChipNav({ activeCount }: { activeCount: number }) {
  return <ChipNav path={usePathname()} activeCount={activeCount} />;
}

function Count({ n }: { n: number }) {
  return (
    <span className="ml-auto rounded-full bg-crit px-1.5 text-[10.5px] font-bold leading-[18px] text-on-crit" aria-label={`${n} active`}>
      {n}
    </span>
  );
}

function RailNav({ path, activeCount }: { path: string | null; activeCount: number }) {
  return (
    <nav aria-label="Main" className="space-y-4 px-3 pb-4">
      {NAV_GROUPS.map((g) => (
        <div key={g.id}>
          <p className="mono-label px-3 pb-1.5 text-muted">{g.label}</p>
          <ul className="space-y-0.5">
        {NAV.map(({ href, label, group }, i) => {
          if (group !== g.id) return null;
          const on = isOn(href, path);
          const Icon = ICON[href];
          return (
            <li key={href}>
              <Link
                href={href}
                aria-current={on ? "page" : undefined}
                className={cx(
                  "relative flex items-center gap-3 rounded-md px-3 py-2.5 text-[13.5px] font-semibold transition-colors",
                  on ? "bg-accent/10 text-accent-deep" : "text-ink-2 hover:bg-panel-2 hover:text-ink",
                )}
              >
                {on && <span className="absolute inset-y-1.5 left-0 w-[3px] rounded-full bg-accent" aria-hidden />}
                <span className={cx("w-5 font-mono text-[10.5px]", on ? "text-accent" : "text-muted")}>{String(i + 1).padStart(2, "0")}</span>
                <Icon className="size-4 shrink-0" aria-hidden />
                <span className="truncate">{label}</span>
                {href === "/incidents" && activeCount > 0 && <Count n={activeCount} />}
              </Link>
            </li>
          );
        })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function ChipNav({ path, activeCount }: { path: string | null; activeCount: number }) {
  return (
    <nav aria-label="Main" className="overflow-x-auto px-4 pb-3">
      <ul className="flex w-max gap-1.5">
        {NAV.map(({ href, label }) => {
          const on = isOn(href, path);
          const Icon = ICON[href];
          return (
            <li key={href}>
              <Link
                href={href}
                aria-current={on ? "page" : undefined}
                className={cx(
                  "flex items-center gap-1.5 whitespace-nowrap rounded-full border px-3 py-1.5 text-[12.5px] font-semibold",
                  on ? "border-accent bg-accent text-white" : "border-line bg-panel text-ink-2",
                )}
              >
                <Icon className="size-3.5" aria-hidden />
                {label}
                {href === "/incidents" && activeCount > 0 && <Count n={activeCount} />}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function Dot({ ok }: { ok: boolean }) {
  return <span className={cx("size-2 shrink-0 rounded-full", ok ? "pulse-dot bg-ok" : "bg-crit")} aria-hidden />;
}

function Conn({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className="flex items-center gap-2 text-xs font-medium" title={label}>
      <Dot ok={ok} />
      <span className={ok ? "text-ink-2" : "text-crit"}>{label}</span>
    </span>
  );
}
