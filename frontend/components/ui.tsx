import {
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  CircleDashed,
  CircleSlash,
  Loader2,
  type LucideIcon,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode, Ref } from "react";
import { NAV_TOTAL } from "@/lib/nav";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

/** A warm-white information panel with a fine parchment border. */
export function Card({ children, className, title, action, icon: Icon, tone }: {
  children: ReactNode;
  className?: string;
  title?: ReactNode;
  action?: ReactNode;
  icon?: LucideIcon;
  /** "crit" gives the panel a crimson rule for failed or critical states; "attention" a marigold one. */
  tone?: "crit" | "attention";
}) {
  return (
    <section
      className={cx(
        "rounded-lg border bg-panel p-5 shadow-[0_1px_0_rgba(41,42,36,0.05)]",
        tone === "crit" ? "border-crit/60 border-l-4 border-l-crit" : tone === "attention" ? "border-line border-l-4 border-l-marigold" : "border-line",
        className,
      )}
    >
      {title && (
        <header className="mb-4 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-line pb-3">
          <h2 className="mono-label flex items-center gap-2 text-ink">
            {Icon && <Icon className="size-3.5 text-accent" aria-hidden />}
            {title}
          </h2>
          <div className="text-xs text-muted">{action}</div>
        </header>
      )}
      {children}
    </section>
  );
}

/** Editorial page header: a numbered section eyebrow with a marigold rule, a large heading, and a standfirst. */
export function PageHeader({ n, title, subtitle, actions }: { n?: number; title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-8 md:mb-10">
      {n != null && (
        <p className="mono-label flex items-center gap-3 text-muted">
          <span className="h-px w-8 bg-marigold" aria-hidden />
          Section {String(n).padStart(2, "0")} of {String(NAV_TOTAL).padStart(2, "0")}
        </p>
      )}
      <h1 className="mt-3 text-4xl font-extrabold leading-[1.02] tracking-[-0.03em] text-ink md:text-[52px]">{title}</h1>
      {subtitle && <p className="mt-3 max-w-3xl text-base leading-relaxed text-ink-2 md:text-[17px]">{subtitle}</p>}
      {actions && <div className="mt-5 flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

type Tone = "ok" | "warn" | "high" | "crit" | "idle" | "info" | "busy";
const TONE: Record<Tone, { cls: string; icon: LucideIcon }> = {
  ok: { cls: "text-ok bg-ok/10 border-ok/30", icon: CheckCircle2 },
  warn: { cls: "text-ink bg-marigold/25 border-marigold/70", icon: AlertTriangle },
  high: { cls: "text-high bg-high/10 border-high/35", icon: ShieldAlert },
  crit: { cls: "text-on-crit bg-crit border-crit", icon: AlertOctagon },
  idle: { cls: "text-muted bg-panel-2 border-line", icon: CircleDashed },
  info: { cls: "text-accent-deep bg-accent/5 border-accent/30", icon: CircleDashed },
  busy: { cls: "text-ink bg-panel border-line-strong", icon: Loader2 },
};

export function Pill({ tone, children, icon }: { tone: Tone; children: ReactNode; icon?: LucideIcon }) {
  const t = TONE[tone];
  const Icon = icon ?? t.icon;
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-[3px] text-[11px] font-semibold uppercase tracking-[0.05em]", t.cls)}>
      <Icon className={cx("size-3", tone === "busy" && "animate-spin")} aria-hidden />
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  healthy: "ok",
  ok: "ok",
  running: "ok",
  warning: "warn",
  degraded: "high",
  down: "crit",
  critical: "crit",
  unknown: "idle",
  inactive: "idle",
};
export function StatusBadge({ status }: { status: string }) {
  return <Pill tone={STATUS_TONE[status] ?? "idle"}>{status}</Pill>;
}

const SEV_TONE: Record<string, Tone> = { low: "idle", medium: "warn", high: "high", critical: "crit" };
export function SeverityBadge({ severity }: { severity: string }) {
  return <Pill tone={SEV_TONE[severity] ?? "idle"}>{severity}</Pill>;
}

const INC: Record<string, { tone: Tone; label: string; icon?: LucideIcon }> = {
  open: { tone: "warn", label: "Detected" },
  investigating: { tone: "busy", label: "AI investigating" },
  awaiting_approval: { tone: "warn", label: "Awaiting approval" },
  recovering: { tone: "busy", label: "Executing recovery" },
  verifying: { tone: "busy", label: "Verifying" },
  recovered: { tone: "ok", label: "Recovered" },
  recovery_failed: { tone: "crit", label: "Recovery failed", icon: XCircle },
  rejected: { tone: "idle", label: "Rejected", icon: CircleSlash },
  auto_resolved: { tone: "ok", label: "Auto-resolved" },
};
export function IncidentStatusBadge({ status }: { status: string }) {
  const s = INC[status] ?? { tone: "idle" as Tone, label: status };
  return (
    <Pill tone={s.tone} icon={s.icon}>
      {s.label}
    </Pill>
  );
}

/**
 * Buttons. `recovery` is reserved for actions that change the monitored system (approve and execute recovery):
 * it is larger, solid emerald and carries a ring, so it never reads as navigation. `danger` is crimson.
 */
export function Button({
  children,
  onClick,
  variant = "secondary",
  disabled,
  busy,
  type = "button",
  className,
  title,
  ariaLabel,
  ref,
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "secondary" | "danger" | "danger-solid" | "ghost" | "success" | "recovery";
  disabled?: boolean;
  busy?: boolean;
  type?: "button" | "submit";
  className?: string;
  title?: string;
  ariaLabel?: string;
  ref?: Ref<HTMLButtonElement>;
}) {
  const v = {
    primary: "bg-accent text-white hover:bg-accent-deep",
    success: "bg-accent text-white hover:bg-accent-deep",
    recovery:
      "bg-accent px-5 py-3 text-[13px] text-white shadow-[0_2px_0_#105c3c] ring-2 ring-accent/25 ring-offset-2 ring-offset-panel hover:bg-accent-deep",
    danger: "border border-crit/70 bg-panel text-crit hover:bg-crit hover:text-white",
    "danger-solid": "bg-crit text-white hover:bg-[#a51f1f]",
    secondary: "border border-line-strong bg-panel text-ink hover:border-ink",
    ghost: "text-muted hover:bg-panel-2 hover:text-ink",
  }[variant];
  return (
    <button
      ref={ref}
      type={type}
      title={title}
      aria-label={ariaLabel}
      onClick={onClick}
      disabled={disabled || busy}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-md px-4 py-2.5 font-[family-name:var(--font-heading)] text-[12.5px] font-bold leading-none tracking-[0.01em] transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-45 [&_svg]:size-4",
        v,
        className,
      )}
    >
      {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

/** A metric tile: label, a large Space Grotesk value and a supporting line. */
export function Stat({ label, value, sub, tone, icon: Icon }: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "ok" | "warn" | "crit" | "idle";
  icon?: LucideIcon;
}) {
  const dot = { ok: "bg-ok", warn: "bg-marigold", crit: "bg-crit", idle: "bg-line-strong" }[tone ?? "idle"];
  return (
    <div className={cx("rounded-lg border bg-panel px-4 pb-3 pt-3.5", tone === "crit" ? "border-crit/50" : "border-line")}>
      <div className="mono-label flex items-center gap-1.5 text-muted">
        {Icon && <Icon className="size-3.5" aria-hidden />}
        <span className="flex-1">{label}</span>
        {tone && <span className={cx("size-2 shrink-0 rounded-full", dot)} aria-label={tone === "crit" ? "over threshold" : tone === "ok" ? "within threshold" : undefined} />}
      </div>
      <div className={cx("metric mt-2 text-[30px] font-semibold leading-none", tone === "crit" ? "text-crit" : "text-ink")}>{value}</div>
      {sub && <div className="mt-1.5 text-xs text-muted">{sub}</div>}
    </div>
  );
}

export function Empty({ icon: Icon = CircleDashed, title, children }: { icon?: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-9 text-center">
      <Icon className="size-6 text-muted" aria-hidden />
      <p className="text-sm font-semibold text-ink-2">{title}</p>
      {children && <div className="max-w-md text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-crit/40 bg-crit/[0.07] px-3 py-2 text-sm text-crit">
      <XCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div>{children}</div>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-lg bg-line/60", className)} />;
}

export function KV({ k, v }: { k: ReactNode; v: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line/70 py-2 text-sm last:border-0">
      <dt className="text-muted">{k}</dt>
      <dd className="text-right font-mono text-[13px] text-ink-2">{v}</dd>
    </div>
  );
}

/** Outlined text link with an arrow. */
export function PillLink({ href, children, external }: { href: string; children: ReactNode; external?: boolean }) {
  const Arrow = external ? ArrowUpRight : ArrowRight;
  const cls =
    "inline-flex items-center gap-2 rounded-md border border-line-strong bg-panel px-3.5 py-2 text-[12.5px] font-semibold text-ink transition-colors hover:border-accent hover:text-accent";
  const inner = (
    <>
      {children}
      <Arrow className="size-3.5" aria-hidden />
    </>
  );
  return external ? (
    <a href={href} target="_blank" rel="noopener noreferrer" className={cls}>{inner}</a>
  ) : (
    <Link href={href} className={cls}>{inner}</Link>
  );
}
