"use client";

import { Bot, Cable, Gauge, KeyRound, Server, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { OperatorDialog } from "@/components/OperatorControl";
import { Button, Card, ErrorNote, KV, PageHeader, Pill, StatusBadge } from "@/components/ui";
import { useOperator } from "@/hooks/useOperator";
import { useSharedPoll } from "@/hooks/usePoll";
import { API_URL, api } from "@/lib/api";
import { duration } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { Thresholds } from "@/lib/types";

const FIELDS: { key: keyof Thresholds; label: string; hint: string; step: number }[] = [
  { key: "cpu_percent", label: "CPU threshold (%)", hint: "of the container's CPU limit", step: 1 },
  { key: "memory_percent", label: "Memory threshold (%)", hint: "of the memory budget", step: 1 },
  { key: "latency_p95_ms", label: "p95 latency threshold (ms)", hint: "synthetic probe p95, 10 s window", step: 50 },
  { key: "error_rate", label: "Error-rate threshold (0–1)", hint: "share of failed requests", step: 0.01 },
  { key: "consecutive_samples", label: "Consecutive samples to confirm", hint: "2 s per sample; filters noise", step: 1 },
  { key: "zscore", label: "Statistical z-score", hint: "deviation from the learned baseline", step: 0.5 },
  { key: "verify_samples", label: "Healthy samples to verify recovery", hint: "all must pass in a row", step: 1 },
  { key: "verify_timeout_s", label: "Verification timeout (s)", hint: "otherwise recovery is marked failed", step: 5 },
];

export default function SettingsPage() {
  const settings = useSharedPoll("settings", api.settings, 10000);
  const status = useSharedPoll("status", api.status, 3000);
  const op = useOperator();
  const [edits, setEdits] = useState<Partial<Thresholds>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [login, setLogin] = useState(false);

  // Server values, overlaid with whatever the operator has edited but not saved yet.
  const form: Partial<Thresholds> = { ...settings.data?.thresholds, ...edits };

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!op) return setLogin(true);
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await api.updateThresholds(form);
      setEdits({});
      setMsg("Thresholds saved. The anomaly engine uses them from the next sample.");
      settings.refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const st = status.data;
  const s = settings.data;
  return (
    <>
      <PageHeader n={sectionOf("/settings")} title="Settings" subtitle="Monitoring configuration, anomaly thresholds, and the state of every integration" />
      <div className="grid gap-x-10 gap-y-12 xl:grid-cols-[1fr_420px]">
        <Card title="Anomaly thresholds" icon={Gauge}>
          <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
            {FIELDS.map((f) => (
              <label key={f.key} className="block">
                <span className="text-sm text-ink-2">{f.label}</span>
                <input type="number" step={f.step} value={form[f.key] ?? ""} required
                  onChange={(e) => setEdits({ ...edits, [f.key]: e.target.value === "" ? undefined : Number(e.target.value) })}
                  className="mt-1 w-full rounded-md border border-line-strong bg-panel px-3 py-2 font-mono text-sm outline-none focus:border-accent" />
                <span className="mt-0.5 block text-xs text-muted">{f.hint}</span>
              </label>
            ))}
            <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
              <Button type="submit" variant="primary" busy={busy}>Save thresholds</Button>
              {!op && <span className="text-xs text-muted">Requires operator sign-in</span>}
              {msg && <span className="text-xs text-ok">{msg}</span>}
            </div>
            {err && <div className="sm:col-span-2"><ErrorNote>{err}</ErrorNote></div>}
          </form>
        </Card>

        <div className="space-y-12">
          <Card title="Backend connectivity" icon={Cable}>
            {status.error ? <ErrorNote>{status.error}</ErrorNote> : (
              <dl>
                <KV k="API URL" v={API_URL} />
                <KV k="Status" v={st ? <StatusBadge status="healthy" /> : "…"} />
                <KV k="Version / env" v={st ? `${st.backend.version} · ${st.backend.environment}` : "…"} />
                <KV k="Uptime" v={duration(st?.backend.uptime_s)} />
                <KV k="Database" v={st?.backend.database ?? "…"} />
              </dl>
            )}
          </Card>
          <Card title="AI integration" icon={Bot} action={st && <Pill tone={st.ai.configured ? "ok" : "warn"}>{st.ai.configured ? "configured" : "fallback only"}</Pill>}>
            <dl>
              <KV k="Provider" v={st?.ai.provider ?? "…"} />
              <KV k="Model chain" v={st?.ai.models?.join(" → ") ?? "…"} />
              <KV k="Fallback" v={st?.ai.fallback ?? "…"} />
              <KV k="Investigations" v={st ? `${st.ai.calls} (${st.ai.fallbacks} via fallback)` : "…"} />
              <KV k="Last engine" v={st?.ai.last_engine ?? "—"} />
              {st?.ai.last_error && <KV k="Last AI error" v={<span className="text-warn">{st.ai.last_error.slice(0, 140)}</span>} />}
            </dl>
            {st && !st.ai.configured && (
              <p className="mt-2 text-xs text-muted">Set <code className="text-ink-2">GEMINI_API_KEY</code> as a backend environment variable to turn on Gemini.</p>
            )}
          </Card>
          <Card title="Demo environment" icon={Server}>
            <dl>
              <KV k="Recovery agent" v={st ? <StatusBadge status={st.agent.online ? "healthy" : "down"} /> : "…"} />
              <KV k="Agent id" v={st?.agent.agent_id ?? "—"} />
              <KV k="Executor" v={st?.agent.executor ?? "—"} />
              <KV k="Prometheus" v={st?.agent.prometheus ?? "—"} />
              <KV k="Last heartbeat" v={st?.agent.last_seen_s != null ? `${st.agent.last_seen_s}s ago` : "—"} />
              <KV k="Recovery target" v={s?.recovery.target_container ?? "…"} />
            </dl>
          </Card>
          <Card title="Safety controls" icon={ShieldCheck}>
            <dl>
              <KV k="Operator auth" v={st ? (st.security.operator_auth_configured ? "enforced" : "NOT configured") : "…"} />
              <KV k="Agent auth" v={st ? (st.security.agent_auth_configured ? "enforced" : "NOT configured") : "…"} />
              <KV k="Approval validity" v={s ? `${s.recovery.approval_ttl_s / 60} min, single use` : "…"} />
              <KV k="Execution timeout" v={s ? `${s.recovery.job_execution_timeout_s}s` : "…"} />
            </dl>
            <h3 className="mb-1 mt-3 text-xs uppercase tracking-wide text-muted">Allowlisted actions</h3>
            <ul className="space-y-1.5 text-sm">
              {s && Object.entries(s.recovery.allowlist).map(([k, v]) => (
                <li key={k}><span className="font-mono text-accent">{k}</span> <span className="text-muted">· risk {v.risk}</span><div className="text-xs text-ink-2">{v.description}</div></li>
              ))}
            </ul>
          </Card>
          <Card title="Operator session" icon={KeyRound}>
            {op ? <p className="text-sm">Signed in as <b>{op.name}</b>. The key is kept in this tab only.</p> : (
              <Button variant="secondary" onClick={() => setLogin(true)}>Operator sign-in</Button>
            )}
          </Card>
        </div>
      </div>
      {login && <OperatorDialog onClose={() => setLogin(false)} />}
    </>
  );
}
