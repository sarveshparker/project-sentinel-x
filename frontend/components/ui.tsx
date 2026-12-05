import {
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  CircleSlash,
  Loader2,
  type LucideIcon,
  ShieldAlert,
  XCircle,
} from "lucide-react";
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
    <section className={cx("rounded-xl border border-line bg-panel", className)}>
      {title && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            {Icon && <Icon className="size-4 text-cyan" aria-hidden />}
            {title}
          </h2>
          {action}
        </header>
      )}
      <div className={title ? "p-4" : ""}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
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
  info: { cls: "text-cyan bg-cyan/10 border-cyan/25", icon: CircleDashed },
  busy: { cls: "text-cyan bg-cyan/10 border-cyan/25", icon: Loader2 },
};

export function Pill({ tone, children, icon }: { tone: Tone; children: ReactNode; icon?: LucideIcon }) {
  const t = TONE[tone];
  const Icon = icon ?? t.icon;
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium", t.cls)}>
      <Icon className={cx("size-3.5", tone === "busy" && "animate-spin")} aria-hidden />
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
    primary: "bg-cyan text-bg hover:bg-cyan/90 font-semibold",
    success: "bg-ok text-bg hover:bg-ok/90 font-semibold",
    danger: "border border-crit/40 text-crit hover:bg-crit/10",
    secondary: "border border-line-strong text-ink-2 hover:border-cyan/50 hover:text-ink",
    ghost: "text-muted hover:text-ink hover:bg-panel-2",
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
        "inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan disabled:cursor-not-allowed disabled:opacity-45",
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
  const bar = { ok: "bg-ok", warn: "bg-warn", crit: "bg-crit", idle: "bg-idle" }[tone ?? "idle"];
  return (
    <div className="relative overflow-hidden rounded-xl border border-line bg-panel px-4 py-3.5">
      <span className={cx("absolute inset-y-0 left-0 w-0.5", tone ? bar : "bg-transparent")} aria-hidden />
      <div className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted">
        {Icon && <Icon className="size-3.5" aria-hidden />}
        {label}
      </div>
      <div className="mt-1.5 font-mono text-2xl font-semibold tabular-nums text-ink">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-muted">{sub}</div>}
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
