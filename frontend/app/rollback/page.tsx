"use client";

import { ArrowRight, GitCommitVertical, Lock, PackageCheck, Rocket, RotateCcw, Scale, ScrollText, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { OpStatus } from "@/components/incident";
import { OperatorDialog } from "@/components/OperatorControl";
import { Button, Card, cx, Empty, ErrorNote, PageHeader, Pill, Stat } from "@/components/ui";
import { useOperator } from "@/hooks/useOperator";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ms, ratio, stamp } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { DeployCheckStatus, Deployment, DeploymentsOverview, DeployRule } from "@/lib/types";

/** What each built-in release of the demo app contains (demo-app/main.py RELEASES). */
const RELEASE_NOTE: Record<string, string> = {
  v1: "Stable checkout.",
  v2: "Adds a promotions lookup to checkout. This is the bad release for the demo: the lookup is slow and fails on some orders.",
};

const CHECK: Record<DeployCheckStatus, { tone: Parameters<typeof Pill>[0]["tone"]; label: string }> = {
  waiting: { tone: "busy", label: "Checking" },
  clean: { tone: "ok", label: "Clean" },
  regressed: { tone: "crit", label: "Regressed" },
  inconclusive: { tone: "warn", label: "Inconclusive" },
  not_deployed: { tone: "idle", label: "Not deployed" },
  verifying: { tone: "busy", label: "Verifying" },
  verified: { tone: "ok", label: "Verified" },
  verification_failed: { tone: "crit", label: "Verification failed" },
};

const METRIC_LABEL: Record<DeployRule["metric"], string> = {
  error_rate: "Error rate",
  latency_p95_ms: "p95 latency",
  availability: "Availability",
};
const fmtMetric = (m: DeployRule["metric"], v: number | null | undefined) => (m === "latency_p95_ms" ? ms(v) : ratio(v));

export default function DeploymentsPage() {
  const q = useSharedPoll("deployments", () => api.deployments(20), 3000);
  const d = q.data;

  return (
    <>
      <PageHeader
        n={sectionOf("/rollback")}
        title="Deployments & Rollback"
        subtitle="Which release of the storefront is running, how each deploy compared with the release before it, and the way back when one goes wrong. Rolling back is a recovery action: it needs an operator's approval and only counts once the app itself reports the previous release."
      />

      <section className="mb-6 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-lg border border-line border-l-4 border-l-accent bg-panel px-5 py-4 text-sm">
        <span className="inline-flex items-center gap-2 font-semibold"><Lock className="size-4 text-accent" aria-hidden /> Safe by design</span>
        <span className="text-ink-2">Only the releases built into the demo app ({d?.deployable.join(", ") ?? "v1, v2"}) on <b className="font-mono text-[13px]">sentinel-demo-app</b></span>
        <span className="text-ink-2">Deploys are a demo control · operator sign-in · audited</span>
        <span className="ml-auto inline-flex items-center gap-2">
          <span className={cx("size-2 rounded-full", d?.agent_online ? "pulse-dot bg-ok" : "bg-crit")} aria-hidden />
          <span className={d?.agent_online ? "text-ink-2" : "font-semibold text-crit"}>{d ? (d.agent_online ? "Agent online" : "Agent offline: nothing can be deployed") : "—"}</span>
        </span>
      </section>

      {q.error && !d && <div className="mb-6"><ErrorNote>{q.error}</ErrorNote></div>}

      <section aria-label="Release state" className="mb-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Running release" icon={GitCommitVertical} value={d?.running_version ?? "—"}
          sub={d ? (d.running_version ? `reported by ${d.service} itself` : "unknown: no fresh telemetry") : "loading"} />
        <Stat label="Last known good" icon={PackageCheck} value={d?.last_known_good?.version ?? "—"}
          sub={d?.last_known_good ? `deployment #${d.last_known_good.deployment_id}: ${d.last_known_good.evidence === "clean" ? "clean regression check" : "verified rollback"}` : "no release has been shown good yet"} />
        <Stat label="Rollback target" icon={RotateCcw} value={d?.rollback_target ?? "—"}
          sub={d ? (d.rollback_target ? "the release before the current deployment" : d.rollback_unavailable_reason) : "loading"} />
        <Stat label="In progress" icon={Rocket} value={d?.in_flight ? `#${d.in_flight.id}` : "—"}
          sub={d?.in_flight ? `${d.in_flight.action.replace(/_/g, " ")} · ${d.in_flight.status}` : "no operation running"} />
      </section>

      {d?.active_incident && <ActiveIncident d={d} />}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_400px]">
        <Card title="Deployment history" icon={ScrollText} action={<span>newest first</span>}>
          {!d ? <Empty title="Loading…" /> : !d.deployments.length ? (
            <Empty icon={Rocket} title="No deployments recorded yet">
              The storefront runs the release it started with. Deploy one with the control on this page and CODE HIRA compares it with the release before it.
            </Empty>
          ) : (
            <ol className="-my-2 divide-y divide-line">{d.deployments.map((x) => <DeploymentRow key={x.id} x={x} />)}</ol>
          )}
        </Card>

        <div className="space-y-6">
          {d && <DeployControl d={d} />}
          <Card title="How a bad deploy is caught" icon={Scale}>
            {d ? (
              <div className="space-y-3 text-sm text-ink-2">
                <p>
                  {d.check.settle_s + d.check.after_window_s} s after a deploy, CODE HIRA compares stored telemetry from the {d.check.before_window_s} s before it
                  (old release) with {d.check.settle_s}–{d.check.settle_s + d.check.after_window_s} s after it (new release). Each side needs at least {d.check.min_samples} samples, otherwise the result is <b>inconclusive</b>.
                </p>
                <p className="font-semibold text-ink">It is a regression if any of these hold:</p>
                <ul className="list-disc space-y-1 pl-5">{d.check.rules.map((r) => <li key={r.metric}>{METRIC_LABEL[r.metric]}: {r.rule}</li>)}</ul>
                <p>
                  A regression opens an incident (or adds to the open one). The diagnosis recommends <b>rolling back</b> when a recorded deploy came shortly before the problem.
                  Live anomaly detection may open the incident sooner, before this check runs.
                </p>
              </div>
            ) : <Empty title="Loading…" />}
          </Card>
        </div>
      </div>
    </>
  );
}

function ActiveIncident({ d }: { d: DeploymentsOverview }) {
  const inc = d.active_incident!;
  return (
    <Card tone="attention" className="mb-6">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <ShieldCheck className="size-5 text-accent" aria-hidden />
        <p className="min-w-60 flex-1 text-ink-2">
          <b className="text-ink">{inc.code}</b> is active ({inc.status.replace(/_/g, " ")}). New deploys are paused. To roll back, review the diagnosis and approve
          <b className="text-ink"> Roll back release + restart</b> in the Recovery Centre{d.rollback_target ? ` (target ${d.rollback_target})` : ""}.
        </p>
        <Link href={`/recovery?id=${inc.id}`} className="inline-flex items-center gap-1 font-semibold text-accent hover:underline">
          Open in Recovery Centre <ArrowRight className="size-4" aria-hidden />
        </Link>
      </div>
    </Card>
  );
}

function DeployControl({ d }: { d: DeploymentsOverview }) {
  const op = useOperator();
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [login, setLogin] = useState(false);

  const blocked = !d.agent_online
    ? "The agent is offline."
    : d.running_version == null
      ? "The running release is unknown until the agent reports it."
      : d.in_flight
        ? `Operation #${d.in_flight.id} is still running.`
        : d.active_incident
          ? `${d.active_incident.code} is active; resolve it first.`
          : null;

  async function deploy(v: string) {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await api.deploy(v);
      setMsg(`Deployment #${r.deployment.id} queued. The agent restarts the app on ${v} and confirms the version.`);
      setConfirming(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Deploy a release" icon={Rocket} action={<Pill tone="info">demo control</Pill>}>
      <ul className="space-y-3">
        {d.deployable.map((v) => {
          const running = v === d.running_version;
          return (
            <li key={v} className={cx("rounded-md border px-4 py-3", confirming === v ? "border-crit/60" : "border-line")}>
              <div className="flex items-center gap-2">
                <span className="font-mono text-lg font-semibold">{v}</span>
                {running && <Pill tone="ok">running</Pill>}
              </div>
              <p className="mt-1 text-xs text-ink-2">{RELEASE_NOTE[v] ?? "—"}</p>
              {!running && (confirming === v ? (
                <div role="alertdialog" aria-label={`Confirm deploy ${v}`} className="mt-3 space-y-2">
                  <p className="text-xs font-semibold text-crit">Deploy {v}? The storefront restarts (a few seconds of downtime).</p>
                  <div className="flex gap-2">
                    <Button variant="danger-solid" className="flex-1" busy={busy} onClick={() => deploy(v)}>Confirm deploy</Button>
                    <Button variant="secondary" disabled={busy} onClick={() => setConfirming(null)}>Cancel</Button>
                  </div>
                </div>
              ) : (
                <Button className="mt-3 w-full" disabled={!!blocked} onClick={() => (op ? setConfirming(v) : setLogin(true))}>
                  <Rocket aria-hidden /> Deploy {v}
                </Button>
              ))}
            </li>
          );
        })}
      </ul>
      {blocked && <p className="mt-3 text-xs text-muted">{blocked}</p>}
      {msg && <p className="mt-3 text-xs font-medium text-ok">{msg}</p>}
      {err && <div className="mt-3"><ErrorNote>{err}</ErrorNote></div>}
      {login && <OperatorDialog onClose={() => setLogin(false)} />}
    </Card>
  );
}

function DeploymentRow({ x }: { x: Deployment }) {
  const c = CHECK[x.check_status] ?? { tone: "idle" as const, label: x.check_status };
  return (
    <li className="py-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        {x.kind === "rollback" ? <RotateCcw className="size-4 text-accent" aria-hidden /> : <Rocket className="size-4 text-muted" aria-hidden />}
        <span className="font-mono text-xs text-muted">#{x.id}</span>
        <span className="font-semibold">{x.kind === "rollback" ? "Rollback" : "Deploy"}</span>
        <span className="font-mono">{x.previous_version ?? "?"} → {x.version}</span>
        <Pill tone={c.tone}>{c.label}</Pill>
        <span className="ml-auto text-xs text-muted">{x.requested_by} · {stamp(x.created_at)}</span>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 pl-7 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1.5">operation #{x.operation.id} <OpStatus status={x.operation.status} /></span>
        <span>{x.deployed_at ? `running since ${stamp(x.deployed_at)}` : "not running"}</span>
        {x.incident && (
          <Link href={`/investigation?id=${x.incident.id}`} className="inline-flex items-center gap-1 font-mono font-semibold text-accent hover:underline">
            {x.incident.code} <ArrowRight className="size-3" aria-hidden />
          </Link>
        )}
        {x.note && <span className="text-muted">{x.note}</span>}
      </div>
      {x.operation.error && <p className="mt-2 pl-7 text-xs text-crit">{x.operation.error}</p>}
      {x.comparison && <Comparison c={x.comparison} />}
    </li>
  );
}

function Comparison({ c }: { c: NonNullable<Deployment["comparison"]> }) {
  const metrics: DeployRule["metric"][] = ["error_rate", "latency_p95_ms", "availability"];
  return (
    <div className="mt-3 overflow-x-auto pl-7">
      <table className="w-full min-w-[420px] text-left text-xs">
        <caption className="sr-only">Before and after this deployment</caption>
        <thead className="text-muted">
          <tr>
            <th className="py-1 pr-3 font-medium">Metric</th>
            <th className="py-1 pr-3 font-medium">Before ({c.before.samples} samples)</th>
            <th className="py-1 pr-3 font-medium">After ({c.after.samples} samples)</th>
            <th className="py-1 font-medium">Verdict</th>
          </tr>
        </thead>
        <tbody className="font-mono">
          {metrics.map((m) => {
            const r = c.rules.find((x) => x.metric === m);
            return (
              <tr key={m} className="border-t border-line/70">
                <td className="py-1.5 pr-3 font-sans text-ink-2">{METRIC_LABEL[m]}</td>
                <td className="py-1.5 pr-3">{fmtMetric(m, c.before[m])}</td>
                <td className={cx("py-1.5 pr-3", r?.regressed && "font-semibold text-crit")}>{fmtMetric(m, c.after[m])}</td>
                <td className="py-1.5 font-sans">{!r ? "—" : r.regressed ? <span className="font-semibold text-crit">worse</span> : <span className="text-ok">ok</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-1 text-[11px] text-muted">Before: {c.windows.before}. After: {c.windows.after}. Checked {stamp(c.checked_at)}.</p>
    </div>
  );
}
