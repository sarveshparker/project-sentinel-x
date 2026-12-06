"use client";

import { ArrowRight, KeyRound, LogOut, ShieldCheck, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useOperator } from "@/hooks/useOperator";
import { api } from "@/lib/api";
import { getRememberedName, setOperator } from "@/lib/operator";
import { Button, cx, ErrorNote } from "./ui";

/** `onDark` is set where the control sits on the near-black rail or header. */
export function OperatorControl({ onDark }: { onDark?: boolean }) {
  const op = useOperator();
  const [open, setOpen] = useState(false);
  // A11Y-002: when the dialog closes, focus returns to the header button (sign-in, or sign-out after signing in).
  const trigger = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !open) trigger.current?.focus();
    wasOpen.current = open;
  }, [open, op]);

  if (op)
    return (
      <div className="flex items-center gap-2">
        <span className={cx("inline-flex min-w-0 items-center gap-1.5 text-xs font-semibold", onDark ? "text-[#7fd1a4]" : "text-ok")}>
          <ShieldCheck className="size-3.5" aria-hidden /> Operator: <b className="truncate font-bold">{op.name}</b>
        </span>
        <Button ref={trigger} variant={onDark ? "night" : "secondary"} onClick={() => setOperator(null)} title="Sign out">
          <LogOut className="size-4" aria-hidden />
          <span className="sr-only sm:not-sr-only">Sign out</span>
        </Button>
      </div>
    );

  return (
    <>
      <Button ref={trigger} variant={onDark ? "night" : "primary"} onClick={() => setOpen(true)} ariaLabel="Operator sign-in" className="whitespace-nowrap">
        Operator sign-in <ArrowRight aria-hidden />
      </Button>
      {open && <OperatorDialog onClose={() => setOpen(false)} />}
    </>
  );
}

export function OperatorDialog({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState(getRememberedName);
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
          limited: "Too many sign-in attempts. Wait a minute and try again.",
          unreachable: "Cannot reach the backend to verify the key.",
          error: "The backend could not verify the key right now. Try again.",
        }[result],
      );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-night/50 p-4 backdrop-blur-[2px]" role="dialog" aria-modal aria-labelledby="op-title">
      <form onSubmit={submit} className="w-full max-w-sm rounded-lg border border-line bg-panel p-6 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 id="op-title" className="flex items-center gap-2 text-xl">
            <KeyRound className="size-4 text-accent" aria-hidden /> Operator sign-in
          </h2>
          <button type="button" onClick={onClose} className="text-muted hover:text-ink" aria-label="Close">
            <X className="size-4" />
          </button>
        </div>
        <p className="mb-4 text-sm text-muted">
          Approving recovery and injecting demo failures requires the operator key. The server checks it on every request.
        </p>
        <label className="mono-label mb-1.5 block text-muted" htmlFor="op-name">Your name (recorded in the audit log)</label>
        <input
          id="op-name"
          autoFocus
          required
          maxLength={80}
          minLength={2}
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="mb-3 w-full rounded-md border border-line-strong bg-panel px-3 py-2 text-sm outline-none focus:border-accent"
        />
        <label className="mono-label mb-1.5 block text-muted" htmlFor="op-key">Operator key</label>
        <input
          id="op-key"
          required
          type="password"
          autoComplete="off"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          className="mb-4 w-full rounded-md border border-line-strong bg-panel px-3 py-2 font-mono text-sm outline-none focus:border-accent"
        />
        {err && <div className="mb-3"><ErrorNote>{err}</ErrorNote></div>}
        <Button type="submit" variant="primary" busy={busy} className="w-full">
          Verify &amp; sign in
        </Button>
      </form>
    </div>
  );
}
