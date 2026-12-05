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

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

export function Card({ children, className, title, action, icon: Icon }: {
  children: ReactNode;
  className?: string;
  title?: ReactNode;
  action?: ReactNode;
  icon?: LucideIcon;
}) {
  return (
    <section className={cx("border-t border-ink", className)}>
      {title && (
        <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 pb-4 pt-2.5">
          <h2 className="mono-label flex items-center gap-2 text-ink">
            {Icon && <Icon className="size-3.5" aria-hidden />}
            {title}
          </h2>
          <div className="text-xs text-muted">{action}</div>
        </header>
      )}
      <div className={title ? "" : "pt-4"}>{children}</div>
    </section>
  );
}

/** Two-column editorial header: a numbered mono label on the left, a large title on the right. */
export function PageHeader({ n, title, subtitle, actions }: { n?: number; title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-12 grid gap-x-6 gap-y-3 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
      <p className="mono-label pt-2 text-muted">( {n ? `${String(n).padStart(2, "0")} / 07 — ` : ""}{title} )</p>
      <div>
        <h1 className="text-5xl font-medium leading-[0.95] tracking-[-0.04em] text-ink md:text-7xl">{title}</h1>
        {subtitle && <p className="mt-4 max-w-2xl text-base leading-snug text-ink-2 md:text-lg">{subtitle}</p>}
        {actions && <div className="mt-6 flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

type Tone = "ok" | "warn" | "high" | "crit" | "idle" | "info" | "busy";
const TONE: Record<Tone, { cls: string; icon: LucideIcon }> = {
  ok: { cls: "text-ok bg-ok/10 border-ok/25", icon: CheckCircle2 },
  warn: { cls: "text-warn bg-warn/10 border-warn/25", icon: AlertTriangle },
  high: { cls: "text-high bg-high/10 border-high/25", icon: ShieldAlert },
  crit: { cls: "text-crit bg-crit/10 border-crit/25", icon: AlertOctagon },
  idle: { cls: "text-idle bg-idle/10 border-idle/25", icon: CircleDashed },
  info: { cls: "text-ink bg-transparent border-ink/30", icon: CircleDashed },
  busy: { cls: "text-ink bg-transparent border-ink/30", icon: Loader2 },
};

export function Pill({ tone, children, icon }: { tone: Tone; children: ReactNode; icon?: LucideIcon }) {
  const t = TONE[tone];
  const Icon = icon ?? t.icon;
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-[3px] font-mono text-[10.5px] font-medium uppercase tracking-[0.06em]", t.cls)}>
      <Icon className={cx("size-3", tone === "busy" && "animate-spin")} aria-hidden />
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  healthy: "ok",
  ok: "ok",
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
  variant?: "primary" | "secondary" | "danger" | "ghost" | "success";
  disabled?: boolean;
  busy?: boolean;
  type?: "button" | "submit";
  className?: string;
  title?: string;
  ariaLabel?: string;
  ref?: Ref<HTMLButtonElement>;
}) {
  const v = {
    primary: "bg-ink text-bg hover:bg-ink/80",
    success: "bg-ok text-bg hover:bg-ok/85",
    danger: "border border-crit text-crit hover:bg-crit hover:text-bg",
    secondary: "border border-ink/25 text-ink hover:border-ink",
    ghost: "text-muted hover:text-ink",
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
        "inline-flex items-center justify-center gap-2 rounded-full px-4 py-2.5 text-[11px] font-medium uppercase leading-none tracking-[0.08em] transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:opacity-40 [&_svg]:size-3.5",
        v,
        className,
      )}
    >
      {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function Stat({ label, value, sub, tone, icon: Icon }: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "ok" | "warn" | "crit" | "idle";
  icon?: LucideIcon;
}) {
  const dot = { ok: "bg-ok", warn: "bg-warn", crit: "bg-crit", idle: "bg-idle" }[tone ?? "idle"];
  return (
    <div className="border-t border-line-strong pb-2 pt-3">
      <div className="mono-label flex items-center gap-1.5 text-muted">
        {tone ? <span className={cx("size-1.5 shrink-0 rounded-full", dot)} aria-hidden /> : Icon && <Icon className="size-3" aria-hidden />}
        {label}
      </div>
      <div className="mt-3 text-[34px] font-medium leading-none tracking-[-0.04em] tabular-nums text-ink">{value}</div>
      {sub && <div className="mt-2 text-xs text-muted">{sub}</div>}
    </div>
  );
}

export function Empty({ icon: Icon = CircleDashed, title, children }: { icon?: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-10 text-center">
      <Icon className="size-6 text-muted" aria-hidden />
      <p className="text-sm font-medium text-ink-2">{title}</p>
      {children && <div className="max-w-md text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="flex items-start gap-2 rounded-lg border border-crit/30 bg-crit/10 px-3 py-2 text-sm text-crit">
      <XCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div>{children}</div>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-lg bg-panel-2", className)} />;
}

export function KV({ k, v }: { k: ReactNode; v: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line/60 py-2 text-sm last:border-0">
      <dt className="text-muted">{k}</dt>
      <dd className="text-right font-mono text-ink-2">{v}</dd>
    </div>
  );
}

/** Pill-shaped text link with an arrow (outlined; `inverse` for use on the black footer). */
export function PillLink({ href, children, inverse, external }: { href: string; children: ReactNode; inverse?: boolean; external?: boolean }) {
  const Arrow = external ? ArrowUpRight : ArrowRight;
  const cls = cx(
    "inline-flex items-center gap-2.5 rounded-full border px-4 py-2.5 text-[11px] font-medium uppercase leading-none tracking-[0.08em] transition-colors",
    inverse ? "border-bg/35 text-bg hover:bg-bg hover:text-ink" : "border-ink/25 text-ink hover:bg-ink hover:text-bg",
  );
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
