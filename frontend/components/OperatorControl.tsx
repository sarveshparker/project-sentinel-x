"use client";

import { KeyRound, LogOut, ShieldCheck, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useOperator } from "@/hooks/useOperator";
import { api } from "@/lib/api";
import { setOperator } from "@/lib/operator";
import { Button, ErrorNote } from "./ui";

export function OperatorControl() {
  const op = useOperator();
  const [open, setOpen] = useState(false);

  if (op)
    return (
      <div className="flex items-center gap-2">
        <span className="hidden items-center gap-1.5 text-xs text-ok sm:inline-flex">
          <ShieldCheck className="size-4" aria-hidden /> Operator: <b className="font-semibold">{op.name}</b>
        </span>
        <Button variant="ghost" onClick={() => setOperator(null)} title="Sign out">
          <LogOut className="size-4" aria-hidden />
          <span className="sr-only sm:not-sr-only">Sign out</span>
        </Button>
      </div>
    );

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        <KeyRound className="size-4" aria-hidden /> Operator sign-in
      </Button>
      {open && <OperatorDialog onClose={() => setOpen(false)} />}
    </>
  );
}

export function OperatorDialog({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const who = name.trim();
    if (who.length < 2) return setErr("Enter your name (at least 2 characters). It is recorded in the audit log.");
    setBusy(true);
    setErr(null);
    const result = await api.verifyOperator(key);
    setBusy(false);
    if (result === "ok") {
      setOperator({ name: who, key });
      onClose();
    } else
      setErr(
        {
          rejected: "The backend rejected this operator key.",
          disabled: "Operator actions are disabled on the server: OPERATOR_API_KEY is not configured.",
          unreachable: "Cannot reach the backend to verify the key.",
          error: "The backend could not verify the key right now. Try again.",
        }[result],
      );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal aria-labelledby="op-title">
      <form onSubmit={submit} className="w-full max-w-sm rounded-xl border border-line-strong bg-panel p-5 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 id="op-title" className="flex items-center gap-2 font-semibold">
            <KeyRound className="size-4 text-cyan" aria-hidden /> Operator sign-in
          </h2>
          <button type="button" onClick={onClose} className="text-muted hover:text-ink" aria-label="Close">
            <X className="size-4" />
          </button>
        </div>
        <p className="mb-4 text-sm text-muted">
          Approving recovery and injecting demo failures requires the operator key. The server checks it on every request.
        </p>
        <label className="mb-1 block text-xs font-medium text-ink-2" htmlFor="op-name">Your name (recorded in the audit log)</label>
        <input
          id="op-name"
          autoFocus
          required
          maxLength={80}
          minLength={2}
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="mb-3 w-full rounded-lg border border-line-strong bg-bg px-3 py-2 text-sm outline-none focus:border-cyan"
        />
        <label className="mb-1 block text-xs font-medium text-ink-2" htmlFor="op-key">Operator key</label>
        <input
          id="op-key"
          required
          type="password"
          autoComplete="off"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          className="mb-4 w-full rounded-lg border border-line-strong bg-bg px-3 py-2 font-mono text-sm outline-none focus:border-cyan"
        />
        {err && <div className="mb-3"><ErrorNote>{err}</ErrorNote></div>}
        <Button type="submit" variant="primary" busy={busy} className="w-full">
          Verify &amp; sign in
        </Button>
      </form>
    </div>
  );
}
