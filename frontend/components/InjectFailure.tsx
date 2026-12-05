"use client";

import { FlaskConical, Zap } from "lucide-react";
import { useState } from "react";
import { useOperator } from "@/hooks/useOperator";
import { api } from "@/lib/api";
import { SCENARIOS } from "@/lib/format";
import type { Scenario } from "@/lib/types";
import { OperatorDialog } from "./OperatorControl";
import { Button, Card, cx, ErrorNote } from "./ui";

export function InjectFailure({ agentOnline }: { agentOnline: boolean }) {
  const op = useOperator();
  const [scenario, setScenario] = useState<Scenario>("cpu_hog");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [login, setLogin] = useState(false);

  async function go() {
    if (!op) return setLogin(true);
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await api.injectFailure(scenario);
      setMsg(`Queued as operation #${r.operation_id}. Watch the charts: detection usually takes 6–10 s.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Demo control: simulate failure" icon={FlaskConical}>
      <p className="mb-3 text-xs text-muted">
        A controlled fault, injected by the local agent into the demo app only. Nothing else is touched.
      </p>
      <div className="grid gap-1.5" role="radiogroup" aria-label="Failure scenario">
        {SCENARIOS.map((s) => (
          <button
            key={s.id}
            role="radio"
            aria-checked={scenario === s.id}
            onClick={() => setScenario(s.id as Scenario)}
            className={cx(
              "rounded-lg border px-3 py-2 text-left transition-colors",
              scenario === s.id ? "border-accent/60 bg-accent/5" : "border-line hover:border-line-strong",
            )}
          >
            <div className="text-sm font-medium text-ink">{s.label}</div>
            <div className="text-xs text-muted">{s.detail}</div>
          </button>
        ))}
      </div>
      <Button variant="danger" busy={busy} onClick={go} className="mt-3 w-full" disabled={!agentOnline}>
        <Zap className="size-4" aria-hidden /> Simulate failure
      </Button>
      {!agentOnline && <p className="mt-2 text-xs text-warn">The recovery agent is offline, so no faults can be injected.</p>}
      {msg && <p className="mt-2 text-xs text-ok">{msg}</p>}
      {err && <div className="mt-2"><ErrorNote>{err}</ErrorNote></div>}
      {login && <OperatorDialog onClose={() => setLogin(false)} />}
    </Card>
  );
}
