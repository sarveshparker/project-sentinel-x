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
    <div className="min-h-screen lg:grid lg:grid-cols-[272px_minmax(0,1fr)]">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-full focus:bg-accent focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Skip to content
      </a>

      {/* Navigation rail (laptop and up) */}
      <aside className="hidden bg-night text-on-night lg:sticky lg:top-0 lg:flex lg:h-screen lg:flex-col">
        <Brand className="px-6 pb-7 pt-7" />
        <div className="min-h-0 flex-1 overflow-y-auto">
          <Suspense fallback={<RailNav path={null} activeCount={activeList.length} />}>
            <ActiveRailNav activeCount={activeList.length} />
          </Suspense>
        </div>
        <div className="mt-auto space-y-3 border-t border-white/10 px-6 py-5">
          <Conn {...backend} />
          <Conn {...agent} />
          <OperatorControl onDark />
        </div>
      </aside>

      {/* overflow-x-clip lets the page header band run edge to edge of this column without a horizontal scrollbar */}
      <div className="flex min-w-0 flex-col overflow-x-clip">
        {/* Top bar (mobile and tablet) */}
        <header className="sticky top-0 z-40 bg-night text-on-night lg:hidden">
          <div className="flex items-center justify-between gap-3 px-4 py-3">
            <Brand compact />
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1.5" title={`${backend.label} · ${agent.label}`}>
                <Dot ok={backend.ok} />
                <Dot ok={agent.ok} />
                <span className="sr-only">{backend.label}. {agent.label}.</span>
              </span>
              <OperatorControl onDark />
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
          <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2 border-t border-line pt-6 text-xs text-muted">
            <span className="font-[family-name:var(--font-heading)] text-[15px] text-ink">
              Detect. Understand. Recover. <span className="text-coral">Verify.</span>
            </span>
            <span>The AI recommends. A human approves. CODE HIRA verifies.</span>
            <span className="mono-label">CODE HIRA · TRIVORA 2026</span>
          </div>
        </footer>
      </div>
    </div>
  );
}

function Brand({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <Link href="/" className={cx("group flex items-center gap-3", className)} aria-label="CODE HIRA: Command Centre">
      <Mark />
      <span className="min-w-0">
        <span className={cx("block whitespace-nowrap font-[family-name:var(--font-heading)] text-[15px] font-medium uppercase leading-none text-on-night", compact ? "tracking-[0.14em]" : "tracking-[0.2em]")}>
          Code Hira
        </span>
        {!compact && <span className="mt-1.5 block text-[10.5px] uppercase tracking-[0.14em] text-on-night-muted">Autonomous AI-SRE</span>}
      </span>
    </Link>
  );
}

/** The CODE HIRA mark: a thin ring with a coral core, drawn in SVG (no image request). */
function Mark() {
  return (
    <svg viewBox="0 0 32 32" className="size-8 shrink-0" aria-hidden>
      <circle cx="16" cy="16" r="14.5" fill="none" stroke="currentColor" strokeOpacity=".55" strokeWidth="1" />
      <circle cx="16" cy="16" r="9" fill="none" stroke="currentColor" strokeOpacity=".35" strokeWidth="1" />
      <circle cx="16" cy="16" r="4.5" className="fill-coral" />
    </svg>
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
        <span className="inline-flex items-center gap-2 font-[family-name:var(--font-heading)] font-semibold uppercase tracking-[0.12em]">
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
            "inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12.5px] font-semibold",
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
    <nav aria-label="Main" className="space-y-6 px-3 pb-6">
      {NAV_GROUPS.map((g) => (
        <div key={g.id}>
          <p className="mono-label px-3 pb-2 text-on-night-muted/70">{g.label}</p>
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
                  "relative flex items-center gap-3 rounded-full px-3 py-2 text-[11.5px] font-medium uppercase tracking-[0.06em] transition-colors",
                  on ? "bg-white/[0.08] text-on-night" : "text-on-night-muted hover:text-on-night",
                )}
              >
                <span className={cx("w-5 font-mono text-[10.5px] tracking-normal", on ? "text-coral" : "text-on-night-muted/60")}>{String(i + 1).padStart(2, "0")}</span>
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
                  "flex items-center gap-1.5 whitespace-nowrap rounded-full border px-3 py-1.5 text-[11.5px] font-medium uppercase tracking-[0.08em]",
                  on ? "border-on-night bg-on-night text-night" : "border-white/20 text-on-night-muted",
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

// These sit on the dark rail and header, so they use lighter shades of the status colours.
function Dot({ ok }: { ok: boolean }) {
  return <span className={cx("size-2 shrink-0 rounded-full", ok ? "pulse-dot bg-[#5fc08a]" : "bg-[#ff6b5e]")} aria-hidden />;
}

function Conn({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className="flex items-center gap-2 text-xs font-medium" title={label}>
      <Dot ok={ok} />
      <span className={ok ? "text-on-night-muted" : "text-[#ff8f84]"}>{label}</span>
    </span>
  );
}
