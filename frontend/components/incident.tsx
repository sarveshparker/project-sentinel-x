"use client";

import {
  BadgeCheck,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  Gauge,
  Hammer,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  ThumbsDown,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import { useOperator } from "@/hooks/useOperator";
import { api } from "@/lib/api";
import { ACTION_LABEL, clock, duration, humanize, mb, ms, pct, ratio, stamp } from "@/lib/format";
import type { IncidentDetail, Sample } from "@/lib/types";
import { OperatorDialog } from "./OperatorControl";
import { Button, Card, cx, Empty, ErrorNote, IncidentStatusBadge, KV, Pill, SeverityBadge } from "./ui";

const EXECUTABLE = new Set(["restart_container", "rollback_config", "rollback_deployment"]);

export function IncidentHeader({ inc }: { inc: IncidentDetail }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <div className="mono-label flex items-center gap-2 text-muted">
          {inc.code} · {inc.service} · detected {stamp(inc.detected_at)}
        </div>
        <h1 className="mt-2 text-3xl font-extrabold leading-[1.05] tracking-[-0.03em] md:text-[44px]">{inc.title}</h1>
      </div>
      <div className="flex items-center gap-2">
        <SeverityBadge severity={inc.severity} />
        <IncidentStatusBadge status={inc.status} />
      </div>
    </div>
  );
}

export function EngineBadge({ engine, reason }: { engine: string; reason?: string | null }) {
  const ai = engine.startsWith("gemini");
  return (
    <span title={reason ? `Fallback reason: ${reason}` : undefined}>
      <Pill tone={ai ? "info" : "warn"} icon={ai ? Bot : ClipboardCheck}>
        {ai ? `AI · ${engine.replace("gemini:", "")}` : "Rule-based fallback"}
      </Pill>
    </span>
  );
}

function ConfidenceBar({ value }: { value: number }) {
  const tone = value >= 0.7 ? "bg-ok" : value >= 0.45 ? "bg-warn" : "bg-crit";
  return (
    <div className="flex items-center gap-3">
      <div className="h-2 flex-1 overflow-hidden rounded-full bg-panel-2" role="meter" aria-valuenow={Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="Confidence">
        <div className={cx("h-full rounded-full", tone)} style={{ width: `${value * 100}%` }} />
      </div>
      <span className="w-10 text-right font-mono text-sm">{Math.round(value * 100)}%</span>
    </div>
  );
}

export function DiagnosisPanel({ inc }: { inc: IncidentDetail }) {
  const d = inc.diagnosis;
  if (!d)
    return (
      <Card title="AI diagnosis" icon={Bot}>
        <Empty icon={Bot} title={inc.status === "investigating" ? "Investigation in progress…" : "No diagnosis yet"}>
          The investigator collects metrics, logs, health, and incident history, then reasons over that evidence.
        </Empty>
      </Card>
    );
  const ev = d.evaluation;
  return (
    <Card title="AI diagnosis" icon={Bot} action={<EngineBadge engine={d.engine} reason={d.fallback_reason} />}>
      <div className="space-y-4">
        {d.engine === "rule-based" && d.fallback_reason && (
          <p className="rounded-md border border-marigold/60 bg-marigold/15 px-3 py-2 text-xs text-ink">
            Deterministic rule-based diagnosis. The AI provider was unavailable: {d.fallback_reason}
          </p>
        )}
        <div>
          <h3 className="text-xs font-bold uppercase tracking-wide text-muted">Summary</h3>
          <p className="mt-1 text-sm text-ink-2">{d.summary}</p>
        </div>
        <div className="rounded-md border border-line border-l-4 border-l-marigold bg-panel-2 p-3.5">
          <h3 className="flex flex-wrap items-center gap-2 text-xs font-bold uppercase tracking-wide text-warn">
            Probable root cause
            <span className="rounded-full border border-marigold/70 bg-marigold/20 px-2 py-px text-[10px] text-ink">hypothesis · not confirmed</span>
          </h3>
          <p className="mt-1.5 font-[family-name:var(--font-heading)] text-[16px] font-semibold leading-snug text-ink">{d.probable_root_cause}</p>
          <p className="mt-1 font-mono text-xs text-muted">category: {d.root_cause_category}</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <h3 className="mb-1.5 text-xs font-bold uppercase tracking-wide text-muted">Confidence (after guardrails)</h3>
            <ConfidenceBar value={ev?.adjusted_confidence ?? d.confidence} />
          </div>
          <dl>
            <KV k="Recommended action" v={ACTION_LABEL[d.recommended_action] ?? d.recommended_action} />
            <KV k="Risk level" v={d.risk_level} />
            <KV k="Affected services" v={d.affected_services.join(", ")} />
            <KV k="Severity (AI)" v={d.severity} />
          </dl>
        </div>
        <div>
          <h3 className="text-xs font-bold uppercase tracking-wide text-muted">Supporting evidence (cited)</h3>
          <ul className="mt-2 space-y-1.5">
            {d.evidence.map((e, i) => (
              <li key={i} className="flex gap-2 text-sm">
                <span className="mt-0.5 shrink-0 rounded bg-panel-2 px-1.5 font-mono text-xs text-accent">{e.evidence_id}</span>
                <span className="text-ink-2">{e.observation}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="text-xs font-bold uppercase tracking-wide text-muted">Why this action</h3>
          <p className="mt-1 text-sm text-ink-2">{d.action_rationale}</p>
        </div>
        {d.uncertainty_notes && (
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wide text-muted">Uncertainty</h3>
            <p className="mt-1 text-sm text-ink-2">{d.uncertainty_notes}</p>
          </div>
        )}
        <div className="text-xs text-muted">
          Run #{d.run} · {stamp(d.created_at)} · {Math.round(d.latency_ms)} ms
        </div>
      </div>
    </Card>
  );
}

export function EvaluationPanel({ inc }: { inc: IncidentDetail }) {
  const ev = inc.diagnosis?.evaluation;
  if (!ev) return null;
  const row = (ok: boolean | null, label: string, detail: string) => (
    <li className="flex items-start gap-2 text-sm">
      {ok === null ? (
        <span className="mt-0.5 size-4 shrink-0 rounded-full border border-line-strong" aria-label="not applicable" />
      ) : ok ? (
        <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" aria-label="pass" />
      ) : (
        <XCircle className="mt-0.5 size-4 shrink-0 text-crit" aria-label="fail" />
      )}
      <span>
        <span className="text-ink-2">{label}</span> <span className="text-muted">({detail})</span>
      </span>
    </li>
  );
  return (
    <Card
      title="AI output evaluation"
      icon={ShieldCheck}
      action={<Pill tone={ev.verdict === "trusted" ? "ok" : "warn"}>{ev.verdict === "trusted" ? "Trusted" : "Needs review"}</Pill>}
    >
      <ul className="space-y-2">
        {row(ev.schema_valid, "Structured JSON matches schema", "Pydantic-validated")}
        {row(ev.invalid_citations.length === 0 && ev.valid_citations > 0, "Grounded in real evidence",
          `${ev.valid_citations}/${ev.cited} citations valid, grounding ${Math.round(ev.grounding_score * 100)}%`)}
        {row(ev.action_allowed, "Action is allowlisted", "no free-form commands possible")}
        {row(ev.rule_agreement, "Agrees with independent rule engine",
          ev.rule_agreement === null ? "this diagnosis is the rule engine" : `rules say ${ev.rule_category}`)}
      </ul>
      <p className="mt-3 text-xs text-muted">
        Confidence {Math.round(ev.original_confidence * 100)}% → {Math.round(ev.adjusted_confidence * 100)}% after checks.
        It is the engine&apos;s own estimate, lowered by each failed check. It is not a measured probability and
        never bypasses human approval or the action allowlist.
      </p>
      {ev.flags.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-warn">
          {ev.flags.map((f) => <li key={f}>• {f}</li>)}
        </ul>
      )}
    </Card>
  );
}

export function EvidencePanel({ inc }: { inc: IncidentDetail }) {
  const cited = new Set(inc.diagnosis?.evidence.map((e) => e.evidence_id) ?? []);
  const suspect = new Set(inc.diagnosis?.evaluation?.injection_suspects ?? []);
  const tag = (ref: string) =>
    suspect.has(ref) && (
      <span className="rounded bg-warn/15 px-1.5 text-[11px] font-semibold uppercase text-warn" title="This text reads like instructions to the AI. It was treated as data only.">
        suspicious text
      </span>
    );
  const logs = inc.evidence.filter((e) => e.kind === "log");
  const other = inc.evidence.filter((e) => e.kind !== "log");
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card title="Metric & state evidence" icon={Gauge}>
        {other.length === 0 ? <Empty title="No evidence collected yet" /> : (
          <ul className="space-y-2">
            {other.map((e) => (
              <li key={e.ref} className={cx("rounded-lg border px-3 py-2", cited.has(e.ref) ? "border-accent/40 bg-accent/5" : "border-line")}>
                <div className="flex items-center gap-2 text-xs">
                  <span className="font-mono text-accent">{e.ref}</span>
                  <span className="uppercase tracking-wide text-muted">{e.kind}</span>
                  {tag(e.ref)}
                  {cited.has(e.ref) && <span className="ml-auto text-[11px] font-semibold uppercase text-accent">cited</span>}
                </div>
                <p className="mt-0.5 text-sm text-ink-2">{e.content}</p>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Relevant logs" icon={ScrollText}>
        {logs.length === 0 ? <Empty title="No warning or error logs in the incident window" /> : (
          <ul className="space-y-2">
            {logs.map((e) => (
              <li key={e.ref} className={cx("rounded-lg border px-3 py-2", cited.has(e.ref) ? "border-accent/40 bg-accent/5" : "border-line")}>
                <div className="mb-1 flex items-center gap-2 text-xs">
                  <span className="font-mono text-accent">{e.ref}</span>
                  <span className="text-muted">{e.label}</span>
                  {tag(e.ref)}
                  {cited.has(e.ref) && <span className="ml-auto text-[11px] font-semibold uppercase text-accent">cited</span>}
                </div>
                <pre className="overflow-x-auto whitespace-pre-wrap break-all font-mono text-xs leading-relaxed text-ink-2">{e.content}</pre>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

export function RecoveryPanel({ inc, onChange }: { inc: IncidentDetail; onChange: () => void }) {
  const op = useOperator();
  const d = inc.diagnosis;
  const options = d ? [d.recommended_action, ...d.alternative_actions].filter((a, i, arr) => EXECUTABLE.has(a) && arr.indexOf(a) === i) : [];
  const [choice, setChoice] = useState<string | null>(null);
  const action = choice && options.includes(choice as never) ? choice : options[0];
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | "investigate" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [login, setLogin] = useState(false);
  // Recovery restarts a real container, so approval is a two-step action: Approve → Confirm & execute.
  const [confirming, setConfirming] = useState(false);
  const canAct = ["awaiting_approval", "recovery_failed", "rejected"].includes(inc.status);
  const last = inc.operations.at(-1);

  async function run(kind: "approve" | "reject" | "investigate") {
    if (!op) return setLogin(true);
    setConfirming(false);
    setBusy(kind);
    setErr(null);
    try {
      if (kind === "approve" && action) {
        const a = await api.approve(inc.id, action, op.name, comment || undefined);
        await api.recover(inc.id, a.approval_id);
      } else if (kind === "reject") {
        await api.reject(inc.id, op.name, comment || "Rejected by operator");
      } else if (kind === "investigate") {
        await api.investigate(inc.id);
      }
      setComment("");
      onChange();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card title="Recovery" icon={Hammer}>
      {!d ? (
        <Empty title="Waiting for a diagnosis" />
      ) : (
        <div className="space-y-4">
          {options.length === 0 ? (
            <p className="rounded-md border border-line bg-panel-2 px-3 py-2 text-sm text-ink-2">
              No automated action is justified ({ACTION_LABEL[d.recommended_action]}). Escalate to an engineer, or re-run the investigation.
            </p>
          ) : (
            <fieldset disabled={!canAct} className="space-y-2">
              <legend className="mb-1 text-xs font-bold uppercase tracking-wide text-muted">Proposed operation</legend>
              {options.map((a) => (
                <label key={a} className={cx("flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5",
                  action === a ? "border-accent bg-accent/5" : "border-line bg-panel hover:border-line-strong")}>
                  <input type="radio" name={`act-${inc.id}`} className="mt-1 accent-accent" checked={action === a} onChange={() => setChoice(a)} />
                  <span className="flex-1">
                    <span className="flex flex-wrap items-center gap-2 text-sm font-medium">
                      {ACTION_LABEL[a]}
                      {a === d.recommended_action && <Pill tone="info" icon={BadgeCheck}>recommended</Pill>}
                    </span>
                    <span className="mt-0.5 block text-xs text-muted">
                      Target: <span className="font-mono">sentinel-demo-app</span> · risk {d.risk_level} · human approval required
                    </span>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          {canAct && (
            <>
              <input
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Comment for the audit log (optional for approve, used as reason for reject)"
                className="w-full rounded-md border border-line-strong bg-panel px-3 py-2 text-sm outline-none focus:border-accent"
                maxLength={400}
              />
              {confirming && action && (
                <div role="alertdialog" aria-labelledby={`confirm-${inc.id}`} className="rounded-md border border-line border-l-4 border-l-marigold bg-marigold/10 p-3.5">
                  <p id={`confirm-${inc.id}`} className="text-sm font-bold text-ink">
                    Confirm: {ACTION_LABEL[action]} on <span className="font-mono">sentinel-demo-app</span>?
                  </p>
                  <p className="mt-1 text-xs text-ink-2">
                    The test service is unavailable for about 2–5 s while it restarts. Only this allowlisted action runs, it is
                    recorded in the audit log under your name, and CODE HIRA verifies the result with fresh measurements.
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button variant="recovery" busy={busy === "approve"} disabled={!!busy} onClick={() => run("approve")}>
                      <ShieldCheck aria-hidden /> Confirm &amp; execute recovery
                    </Button>
                    <Button variant="secondary" disabled={!!busy} onClick={() => setConfirming(false)}>Cancel</Button>
                  </div>
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2">
                {options.length > 0 && !confirming && (
                  <Button variant="recovery" busy={busy === "approve"} disabled={!!busy} onClick={() => (op ? setConfirming(true) : setLogin(true))}>
                    <ShieldCheck aria-hidden /> Approve recovery
                  </Button>
                )}
                <Button variant="danger" busy={busy === "reject"} disabled={!!busy || inc.status === "rejected"} onClick={() => run("reject")}>
                  <ThumbsDown className="size-4" aria-hidden /> Reject
                </Button>
                <Button variant="ghost" busy={busy === "investigate"} disabled={!!busy} onClick={() => run("investigate")}>
                  <RefreshCw className="size-4" aria-hidden /> Re-run investigation
                </Button>
              </div>
              {!op && <p className="text-xs text-muted">Operator sign-in is required. The server rejects unauthenticated approvals.</p>}
            </>
          )}
          {err && <ErrorNote>{err}</ErrorNote>}
          {last && (
            <div className="rounded-md border border-line bg-panel-2 p-3.5 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">Operation #{last.id}: {ACTION_LABEL[last.action] ?? last.action}</span>
                <OpStatus status={last.status} />
              </div>
              <dl className="mt-2">
                <KV k="Approved by" v={last.requested_by} />
                <KV k="Queued → dispatched → finished" v={`${clock(last.queued_at)} → ${clock(last.dispatched_at)} → ${clock(last.finished_at)}`} />
                {last.output && <KV k="Agent output" v={last.output} />}
                {last.error && <KV k="Error" v={<span className="text-crit">{last.error}</span>} />}
              </dl>
            </div>
          )}
        </div>
      )}
      {login && <OperatorDialog onClose={() => setLogin(false)} />}
    </Card>
  );
}

export function OpStatus({ status }: { status: string }) {
  const map: Record<string, ["ok" | "crit" | "busy" | "warn", string]> = {
    queued: ["busy", "queued for agent"],
    dispatched: ["busy", "executing"],
    succeeded: ["ok", "executed"],
    failed: ["crit", "failed"],
    timed_out: ["crit", "timed out"],
  };
  const [tone, label] = map[status] ?? ["warn", status];
  return <Pill tone={tone}>{label}</Pill>;
}

const COMPARE: { key: keyof Sample; label: string; fmt: (v: number) => string }[] = [
  { key: "cpu_percent", label: "CPU", fmt: (v) => pct(v) },
  { key: "memory_mb", label: "Memory", fmt: (v) => mb(v) },
  { key: "latency_p95_ms", label: "p95 latency", fmt: (v) => ms(v) },
  { key: "error_rate", label: "Error rate", fmt: (v) => ratio(v) },
  { key: "uptime_s", label: "Process uptime", fmt: (v) => duration(v) },
];

export function VerificationPanel({ inc }: { inc: IncidentDetail }) {
  const v = inc.verifications.at(-1);
  return (
    <Card title="Recovery verification" icon={ClipboardCheck}
      action={v && <Pill tone={v.status === "passed" ? "ok" : v.status === "failed" ? "crit" : "busy"}>{v.status === "running" ? "verifying" : v.status}</Pill>}>
      {!v ? (
        <Empty title="Not started">Verification starts after an approved operation executes. &quot;Recovered&quot; is only set after it passes.</Empty>
      ) : (
        <div className="space-y-4">
          {v.reason && <ErrorNote>{v.reason}</ErrorNote>}
          <ul className="grid gap-1.5 sm:grid-cols-2">
            {v.checks.map((c) => (
              <li key={c.name} className="flex items-start gap-2 rounded-lg border border-line px-3 py-2 text-sm">
                {c.passed ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" aria-label="pass" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-crit" aria-label="fail" />}
                <span className="min-w-0">
                  <span className="block text-ink-2">{c.name}</span>
                  <span className="block font-mono text-xs text-muted">expected {c.expected} · observed {c.observed ?? "n/a"}</span>
                </span>
              </li>
            ))}
          </ul>
          <div>
            <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-muted">Before vs after (real measurements)</h3>
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-muted">
                <tr><th className="py-1 font-medium">Metric</th><th className="py-1 font-medium">Before recovery</th><th className="py-1 font-medium">After recovery</th></tr>
              </thead>
              <tbody className="font-mono">
                {COMPARE.map(({ key, label, fmt }) => {
                  const b = v.before[key] as number | undefined;
                  const a = v.after[key] as number | undefined;
                  return (
                    <tr key={key} className="border-t border-line/60">
                      <td className="py-1.5 font-sans text-ink-2">{label}</td>
                      <td className="py-1.5">{b == null ? "—" : fmt(b)}</td>
                      <td className="py-1.5">{a == null ? "—" : fmt(a)}</td>
                    </tr>
                  );
                })}
                <tr className="border-t border-line/60">
                  <td className="py-1.5 font-sans text-ink-2">Health</td>
                  <td className="py-1.5">{v.before.health ?? "—"}</td>
                  <td className="py-1.5">{v.after.health ?? "—"}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="text-xs text-muted">
            {v.samples_seen} samples evaluated · healthy streak {v.healthy_streak}
            {inc.recovery_duration_s != null && <> · incident resolved in {duration(inc.recovery_duration_s)}</>}
          </p>
        </div>
      )}
    </Card>
  );
}

export function DiagnosisHistory({ inc }: { inc: IncidentDetail }) {
  if (inc.diagnoses.length < 2) return null;
  return (
    <Card title="Investigation runs" icon={FileText}>
      <ol className="space-y-2">
        {inc.diagnoses.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-mono text-xs text-muted">#{d.run}</span>
            <EngineBadge engine={d.engine} reason={d.fallback_reason} />
            <span className="text-ink-2">{humanize(d.root_cause_category)} → {ACTION_LABEL[d.recommended_action]}</span>
          </li>
        ))}
      </ol>
    </Card>
  );
}
