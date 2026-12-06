"use client";

import {
  ArrowRight,
  Cpu,
  FileWarning,
  FlaskConical,
  Gauge,
  Hourglass,
  Lock,
  type LucideIcon,
  MemoryStick,
  TrendingUp,
  Power,
  Rocket,
  ScrollText,
  ShieldAlert,
  Unplug,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { OpStatus } from "@/components/incident";
import { OperatorDialog } from "@/components/OperatorControl";
import { Button, Card, cx, Empty, ErrorNote, PageHeader, Pill, StatusBadge } from "@/components/ui";
import { useOperator } from "@/hooks/useOperator";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ms, pct, ratio, SCENARIOS, type ScenarioInfo, stamp } from "@/lib/format";
import type { IncidentSummary, Operation, Scenario } from "@/lib/types";

const ICON: Record<Scenario, LucideIcon> = {
  cpu_hog: Cpu,
  memory_leak: MemoryStick,
  gradual_leak: TrendingUp,
  latency_spike: Hourglass,
  crash: Power,
  error_storm: Unplug,
  bad_config: FileWarning,
};

export default function FailureLabPage() {
  const m = useSharedPoll("metrics", api.metrics, 2000);
  const ops = useSharedPoll("operations:30", () => api.operations(30), 2500);
  const inc = useSharedPoll("incidents:all:30", () => api.incidents("all", 30), 3000);
  const snap = m.data;
  const s = snap?.target.sample;
  const agentOnline = !!snap?.agent.online;
  const injections = (ops.data?.operations ?? []).filter((o) => o.action === "inject_failure").slice(0, 8);

  return (
    <>
      <PageHeader
        n={6}
        title="Failure Injection Lab"
        subtitle="Controlled simulations for the demonstration. Each one runs only against the authorized test application, through the local agent's allowlist."
      />

      <section className="mb-6 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-lg border border-line border-l-4 border-l-accent bg-panel px-5 py-4 text-sm">
        <span className="inline-flex items-center gap-2 font-semibold"><Lock className="size-4 text-accent" aria-hidden /> Safe by design</span>
        <span className="text-ink-2">Target: <b className="font-mono text-[13px]">sentinel-demo-app</b> ({snap?.target.service ?? "shopfront-api"}) only</span>
        <span className="text-ink-2">6 allowlisted scenarios · operator sign-in · audited</span>
        <span className="ml-auto inline-flex items-center gap-2">
          <span className={cx("size-2 rounded-full", agentOnline ? "pulse-dot bg-ok" : "bg-crit")} aria-hidden />
          <span className={agentOnline ? "text-ink-2" : "font-semibold text-crit"}>{agentOnline ? `Agent online · executor ${snap?.agent.executor}` : "Agent offline: faults cannot be injected"}</span>
        </span>
      </section>

      {/* Live readout, so the effect of an injection is visible on this page */}
      <section aria-label="Live readout" aria-live="polite" className="mb-8 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-5">
        {[
          { k: "Health", v: s ? <StatusBadge status={s.health} /> : "—" },
          { k: "CPU", v: pct(s?.cpu_percent), bad: (s?.cpu_percent ?? 0) > (snap?.thresholds.cpu_percent ?? Infinity) },
          { k: "Memory", v: pct(s?.memory_percent), bad: (s?.memory_percent ?? 0) > (snap?.thresholds.memory_percent ?? Infinity) },
          { k: "p95 latency", v: ms(s?.latency_p95_ms), bad: (s?.latency_p95_ms ?? 0) > (snap?.thresholds.latency_p95_ms ?? Infinity) },
          { k: "Error rate", v: ratio(s?.error_rate), bad: (s?.error_rate ?? 0) > (snap?.thresholds.error_rate ?? Infinity) },
        ].map((x) => (
          <div key={x.k} className="bg-panel px-4 py-3">
            <div className="mono-label text-muted">{x.k}</div>
            <div className={cx("metric mt-1 text-2xl font-semibold", "bad" in x && x.bad ? "text-crit" : "text-ink")}>{x.v}</div>
          </div>
        ))}
      </section>

      <h2 className="mono-label mb-3 text-muted">Core simulations</h2>
      <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-4">
        {SCENARIOS.filter((x) => x.core).map((x) => <ScenarioCard key={x.id} s={x} agentOnline={agentOnline} />)}
      </div>

      <h2 className="mono-label mb-3 mt-8 text-muted">Advanced stories</h2>
      <div className="grid gap-4 md:grid-cols-2">
        {SCENARIOS.filter((x) => !x.core).map((x) => <ScenarioCard key={x.id} s={x} agentOnline={agentOnline} />)}
      </div>

      <Link
        href="/rollback"
        className="mt-4 flex flex-wrap items-center gap-3 rounded-lg border border-line bg-panel p-5 transition-colors hover:border-accent"
      >
        <span className="grid size-10 place-items-center rounded-md bg-marigold/25 text-ink"><Rocket className="size-5" aria-hidden /></span>
        <span className="min-w-60 flex-1">
          <span className="block text-lg font-extrabold tracking-[-0.01em]">Bad deployment</span>
          <span className="block text-sm text-ink-2">Deploy release v2 of the storefront and watch CODE HIRA compare it with v1, open an incident and recommend an approved rollback.</span>
        </span>
        <span className="inline-flex items-center gap-1 text-sm font-semibold text-accent">Deployments <ArrowRight className="size-4" aria-hidden /></span>
      </Link>

      <Card title="Recent injections" icon={ScrollText} className="mt-8" action={<span>and the incident CODE HIRA opened for each</span>}>
        {!injections.length ? <Empty icon={FlaskConical} title="No injections yet">Pick a simulation above. Detection usually takes 6–10 seconds.</Empty> : (
          <ul className="-my-2 divide-y divide-line">
            {injections.map((o) => <InjectionRow key={o.id} op={o} incidents={inc.data?.incidents ?? []} />)}
          </ul>
        )}
      </Card>
    </>
  );
}

function ScenarioCard({ s, agentOnline }: { s: ScenarioInfo; agentOnline: boolean }) {
  const op = useOperator();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [login, setLogin] = useState(false);
  const Icon = ICON[s.id];

  async function inject() {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await api.injectFailure(s.id);
      setMsg(`Queued as operation #${r.operation_id}. Watch the readout above.`);
      setConfirming(false);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className={cx("flex flex-col rounded-lg border bg-panel p-5", confirming ? "border-crit/60" : "border-line")}>
      <div className="flex items-start justify-between gap-3">
        <span className={cx("grid size-10 place-items-center rounded-md", s.disruptive ? "bg-crit/10 text-crit" : "bg-marigold/25 text-ink")}>
          <Icon className="size-5" aria-hidden />
        </span>
        {s.disruptive && <Pill tone="high" icon={ShieldAlert}>stops the service</Pill>}
      </div>
      <h3 className="mt-4 text-lg font-extrabold tracking-[-0.01em]">{s.label}</h3>
      <p className="mt-1 text-sm text-ink-2">{s.detail}</p>
      <p className="mt-3 rounded-md bg-panel-2 px-3 py-2 text-xs text-ink-2">
        <b className="text-ink">CODE HIRA should detect:</b> {s.expect}
      </p>
      <div className="mt-auto pt-4">
        {!confirming ? (
          <Button variant="danger" className="w-full" disabled={!agentOnline} onClick={() => (op ? setConfirming(true) : setLogin(true))}>
            <Zap aria-hidden /> {s.label}
          </Button>
        ) : (
          <div role="alertdialog" aria-label={`Confirm ${s.label}`} className="space-y-2">
            <p className="text-xs font-semibold text-crit">
              Inject “{s.label}” into the test application{s.disruptive ? ". It will stop answering until CODE HIRA recovers it" : ""}?
            </p>
            <div className="flex gap-2">
              <Button variant="danger-solid" className="flex-1" busy={busy} onClick={inject}>Confirm injection</Button>
              <Button variant="secondary" disabled={busy} onClick={() => setConfirming(false)}>Cancel</Button>
            </div>
          </div>
        )}
        {msg && <p className="mt-2 text-xs font-medium text-ok">{msg}</p>}
        {err && <div className="mt-2"><ErrorNote>{err}</ErrorNote></div>}
      </div>
      {login && <OperatorDialog onClose={() => setLogin(false)} />}
    </article>
  );
}

function InjectionRow({ op, incidents }: { op: Operation; incidents: IncidentSummary[] }) {
  const scenario = String(op.params.scenario) as Scenario;
  const info = SCENARIOS.find((x) => x.id === scenario);
  const t0 = new Date(op.queued_at).getTime();
  // The first incident detected after this injection (within 3 minutes) is the one it caused.
  const caused = [...incidents]
    .reverse()
    .find((i) => {
      const t = new Date(i.detected_at).getTime();
      return t >= t0 && t - t0 < 180_000;
    });
  const Icon = ICON[scenario] ?? Gauge;
  return (
    <li className="flex flex-wrap items-center gap-3 py-3 text-sm">
      <Icon className="size-4 text-muted" aria-hidden />
      <span className="font-mono text-xs text-muted">#{op.id}</span>
      <span className="min-w-40 flex-1 font-semibold">{info?.label ?? scenario}</span>
      <span className="text-xs text-muted">{op.requested_by} · {stamp(op.queued_at)}</span>
      <OpStatus status={op.status} />
      {caused ? (
        <Link href={`/investigation?id=${caused.id}`} className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-accent hover:underline">
          {caused.code} <ArrowRight className="size-3" aria-hidden />
        </Link>
      ) : (
        <span className="text-xs text-muted">no incident yet</span>
      )}
    </li>
  );
}
