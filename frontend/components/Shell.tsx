"use client";

import {
  Activity,
  BrainCircuit,
  History,
  LayoutDashboard,
  Server,
  Settings,
  ShieldAlert,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, Suspense } from "react";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { OperatorControl } from "./OperatorControl";
import { cx } from "./ui";

const NAV = [
  { href: "/", label: "Command Center", icon: LayoutDashboard },
  { href: "/services", label: "Services", icon: Server },
  { href: "/incidents", label: "Incidents", icon: ShieldAlert },
  { href: "/investigation", label: "AI Investigation", icon: BrainCircuit },
  { href: "/recovery", label: "Recovery Center", icon: Wrench },
  { href: "/history", label: "Incident History", icon: History },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function Shell({ children }: { children: ReactNode }) {
  const { data: health, error } = useSharedPoll("health", api.health, 5000);
  const { data: active } = useSharedPoll("incidents:active:20", () => api.incidents("active", 20), 4000);
  const activeCount = active?.incidents.length ?? 0;

  return (
    <div className="flex min-h-screen">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-lg focus:bg-cyan focus:px-3 focus:py-2 focus:text-sm focus:font-semibold focus:text-bg"
      >
        Skip to content
      </a>
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line bg-panel/60 lg:flex">
        <div className="flex items-center gap-2.5 px-5 py-5">
          <div className="grid size-8 place-items-center rounded-lg bg-cyan/15 ring-1 ring-cyan/40">
            <Activity className="size-4.5 text-cyan" aria-hidden />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-bold tracking-wide">SENTINEL X</div>
            <div className="text-[11px] text-muted">Autonomous AI-SRE</div>
          </div>
        </div>
        <Suspense fallback={<SideNav path={null} activeCount={activeCount} />}>
          <ActiveNav kind="side" activeCount={activeCount} />
        </Suspense>
        <p className="px-5 py-4 text-[11px] leading-relaxed text-muted">
          Don&apos;t just monitor systems.
          <br />
          <span className="text-ink-2">Make them resilient.</span>
        </p>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between gap-4 border-b border-line bg-bg/85 px-4 py-3 backdrop-blur sm:px-6">
          <div className="flex min-w-0 items-center gap-3 text-xs sm:gap-4">
            <span className="whitespace-nowrap font-semibold lg:hidden">SENTINEL X</span>
            <Conn ok={!error && !!health} label={error ? "Backend unreachable" : health ? `Backend v${health.version}` : "Connecting…"} />
            <Conn ok={!!health?.agent_online} label={health?.agent_online ? "Recovery agent online" : "Recovery agent offline"} />
          </div>
          <OperatorControl />
        </header>
        <div className="relative lg:hidden">
          <Suspense fallback={<MobileNav path={null} />}>
            <ActiveNav kind="mobile" activeCount={activeCount} />
          </Suspense>
          {/* UX-001: hints that the nav scrolls sideways */}
          <div className="pointer-events-none absolute inset-y-0 right-0 w-10 bg-gradient-to-l from-bg to-transparent" aria-hidden />
        </div>
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1400px] flex-1 px-4 py-6 outline-none sm:px-6">{children}</main>
      </div>
    </div>
  );
}

const isOn = (href: string, path: string | null) => !!path && (href === "/" ? path === "/" : path.startsWith(href));

// usePathname() is runtime data on dynamic routes, so it is isolated behind Suspense.
function ActiveNav({ kind, activeCount }: { kind: "side" | "mobile"; activeCount: number }) {
  const path = usePathname();
  return kind === "side" ? <SideNav path={path} activeCount={activeCount} /> : <MobileNav path={path} />;
}

function SideNav({ path, activeCount }: { path: string | null; activeCount: number }) {
  return (
    <nav className="flex flex-1 flex-col gap-0.5 px-3" aria-label="Main">
      {NAV.map(({ href, label, icon: Icon }) => {
        const on = isOn(href, path);
        return (
          <Link
            key={href}
            href={href}
            aria-current={on ? "page" : undefined}
            className={cx(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
              on ? "bg-cyan/10 text-ink ring-1 ring-cyan/25" : "text-muted hover:bg-panel-2 hover:text-ink",
            )}
          >
            <Icon className={cx("size-4", on && "text-cyan")} aria-hidden />
            <span className="flex-1">{label}</span>
            {href === "/incidents" && activeCount > 0 && (
              <span className="rounded-full bg-crit/20 px-1.5 text-[11px] font-semibold text-crit">{activeCount}</span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}

function MobileNav({ path }: { path: string | null }) {
  return (
    <nav className="flex gap-1 overflow-x-auto border-b border-line py-2 pl-3 pr-10 lg:hidden" aria-label="Main mobile">
      {NAV.map(({ href, label }) => (
        <Link key={href} href={href} aria-current={isOn(href, path) ? "page" : undefined} className={cx("whitespace-nowrap rounded-md px-2.5 py-1 text-xs",
          isOn(href, path) ? "bg-cyan/10 text-ink" : "text-muted")}>
          {label}
        </Link>
      ))}
    </nav>
  );
}

function Conn({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-muted" title={label}>
      <span className={cx("size-2 shrink-0 rounded-full", ok ? "pulse-dot bg-ok" : "bg-crit")} aria-hidden />
      {/* UX-001: dot only on small screens; the label stays available to screen readers */}
      <span className={cx("max-sm:sr-only whitespace-nowrap", ok ? "text-ink-2" : "text-crit")}>{label}</span>
    </span>
  );
}
