"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, Suspense } from "react";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { isOn, NAV } from "@/lib/nav";
import { OperatorControl } from "./OperatorControl";
import { cx, PillLink } from "./ui";
import { Wordmark } from "./Wordmark";

const REPO = "https://github.com/sarveshparker/project-sentinel-x";

export function Shell({ children }: { children: ReactNode }) {
  const { data: health, error } = useSharedPoll("health", api.health, 5000);
  const { data: active } = useSharedPoll("incidents:active:20", () => api.incidents("active", 20), 4000);
  const activeCount = active?.incidents.length ?? 0;

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-full focus:bg-ink focus:px-4 focus:py-2 focus:text-xs focus:font-medium focus:uppercase focus:tracking-wider focus:text-bg"
      >
        Skip to content
      </a>

      <header className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-6 px-4.5 pb-8 pt-4">
        <div className="min-w-0">
          <Link href="/" className="display-heavy inline-block text-[15px] leading-none tracking-[-0.02em]" aria-label="Sentinel X: Command Center">
            SENTINEL X
          </Link>
          <p className="mt-3 text-lg font-medium leading-[1.1] tracking-[-0.01em] sm:text-[22px]">
            Don&apos;t just monitor systems.
            <br />
            Make them resilient.
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-3">
            <OperatorControl />
            <Conn ok={!error && !!health} label={error ? "Backend unreachable" : health ? `Backend v${health.version}` : "Connecting…"} />
            <Conn ok={!!health?.agent_online} label={health?.agent_online ? "Agent online" : "Agent offline"} />
          </div>
        </div>
        <Suspense fallback={<StackNav path={null} activeCount={activeCount} />}>
          <ActiveNav activeCount={activeCount} />
        </Suspense>
      </header>

      <main id="main" tabIndex={-1} className="w-full flex-1 px-4.5 pb-20 outline-none">
        {children}
      </main>

      <footer className="bg-ink px-4.5 pb-4 pt-16 text-bg">
        <div className="grid items-end gap-10 md:grid-cols-[minmax(0,1fr)_auto]">
          <div>
            <p className="mono-label text-bg/55">( Autonomous AI-SRE )</p>
            <p className="mt-4 text-5xl font-medium leading-[0.95] tracking-[-0.035em] md:text-7xl">
              Detect. Diagnose.
              <br />
              Recover. Verify.
            </p>
            <div className="mt-8 flex flex-wrap gap-2">
              <PillLink href="/incidents" inverse>Incidents</PillLink>
              <PillLink href="/recovery" inverse>Recovery center</PillLink>
              <PillLink href={REPO} inverse external>Source code</PillLink>
            </div>
          </div>
          <ul className="text-2xl font-medium leading-[1.15] tracking-[-0.01em]">
            {NAV.slice(1).map(({ href, label }) => (
              <li key={href}>
                <Link href={href} className="transition-opacity hover:opacity-60">{label}</Link>
              </li>
            ))}
          </ul>
        </div>
        <Wordmark className="mt-16 text-bg" live="dark" />
        <div className="mono-label mt-4 flex flex-wrap justify-between gap-x-6 gap-y-2 text-bg/55">
          <span>© 2026 — Project Sentinel X · TRIVORA 2026</span>
          <span>The AI recommends. A human approves. Sentinel verifies.</span>
        </div>
      </footer>
    </div>
  );
}

// usePathname() is runtime data on dynamic routes, so it is isolated behind Suspense.
function ActiveNav({ activeCount }: { activeCount: number }) {
  return <StackNav path={usePathname()} activeCount={activeCount} />;
}

function StackNav({ path, activeCount }: { path: string | null; activeCount: number }) {
  return (
    <nav aria-label="Main">
      <ul className="text-right text-[11px] font-bold uppercase leading-[1.25] tracking-[0.03em] sm:text-xs">
        {NAV.map(({ href, label }) => {
          const on = isOn(href, path);
          return (
            <li key={href}>
              <Link
                href={href}
                aria-current={on ? "page" : undefined}
                className={cx(
                  "inline-flex items-center gap-1.5 py-px transition-opacity hover:opacity-50",
                  on && "underline decoration-[1.5px] underline-offset-[3px]",
                )}
              >
                {href === "/incidents" && activeCount > 0 && (
                  <span className="rounded-full bg-crit px-1.5 text-[10px] leading-4 text-bg" aria-label={`${activeCount} active`}>
                    {activeCount}
                  </span>
                )}
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function Conn({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className="mono-label inline-flex items-center gap-1.5" title={label}>
      <span className={cx("size-1.5 shrink-0 rounded-full", ok ? "pulse-dot bg-ok" : "bg-crit")} aria-hidden />
      <span className={cx("whitespace-nowrap", ok ? "text-ink-2" : "text-crit")}>{label}</span>
    </span>
  );
}
