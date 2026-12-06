"use client";

import { ArrowUp, Bot, Eye, FileSearch, Lock, MessageSquarePlus, ShieldCheck, Sparkles, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { type FormEvent, type KeyboardEvent, type ReactNode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Button, Card, cx, ErrorNote, PageHeader, Pill, Skeleton } from "@/components/ui";
import { useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { clock } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { CopilotCitation, CopilotMessage, CopilotStatus } from "@/lib/types";

const STORE_KEY = "sentinel.copilot.conversation";
const MAX_LEN = 500;

function storedConversation(): string | null {
  try {
    return sessionStorage.getItem(STORE_KEY);
  } catch {
    return null;
  }
}

function remember(id: string | null) {
  try {
    if (id) sessionStorage.setItem(STORE_KEY, id);
    else sessionStorage.removeItem(STORE_KEY);
  } catch {}
}

// sessionStorage is read through useSyncExternalStore so the server render and the first browser render agree
// (both: no conversation); React then re-renders with the stored id.
const noSubscribe = () => () => {};
const serverSnapshot = () => null;

export default function CopilotPage() {
  const status = useSharedPoll("copilot-status", api.copilotStatus, 15000);
  const storedId = useSyncExternalStore(noSubscribe, storedConversation, serverSnapshot);
  // undefined: follow the stored id (page load); string or null: set by this page (asked, or started over).
  const [override, setOverride] = useState<string | null | undefined>(undefined);
  const conversationId = override === undefined ? storedId : override;
  const [messages, setMessages] = useState<CopilotMessage[]>([]);
  const [loadedFor, setLoadedFor] = useState<string | null>(null);
  const restoring = storedId !== null && override === undefined && loadedFor !== storedId;
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Restore this tab's conversation after a reload (the id lives in sessionStorage, the messages on the server).
  useEffect(() => {
    if (!storedId || override !== undefined) return;
    let live = true;
    api
      .copilotConversation(storedId)
      .then((c) => live && setMessages(c.messages))
      .catch(() => {
        if (!live) return;
        remember(null);
        setOverride(null); // expired or deleted on the server: start fresh
      })
      .finally(() => live && setLoadedFor(storedId));
    return () => {
      live = false;
    };
  }, [storedId, override]);

  useEffect(() => {
    if (messages.length) endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [messages.length, pending]);

  async function send(question: string) {
    const q = question.trim();
    if (!q || pending) return;
    setError(null);
    setPending(true);
    const optimistic: CopilotMessage = {
      id: -Date.now(), role: "user", content: q, engine: null, fallback_reason: null, citations: [], tools: [],
      guardrails: {}, latency_ms: 0, created_at: new Date().toISOString(),
    };
    setMessages((m) => [...m, optimistic]);
    setDraft("");
    try {
      const r = await api.copilotAsk(q, conversationId);
      setOverride(r.conversation_id);
      remember(r.conversation_id);
      setMessages((m) => [...m, r.message]);
      status.refresh?.();
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== optimistic.id));
      setDraft(q);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPending(false);
      inputRef.current?.focus();
    }
  }

  function reset() {
    remember(null);
    setOverride(null);
    setMessages([]);
    setError(null);
    inputRef.current?.focus();
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    send(draft);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(draft);
    }
  };

  const s = status.data;
  return (
    <>
      <PageHeader
        n={sectionOf("/copilot")}
        title="Copilot"
        subtitle="Ask about CODE HIRA in plain English. Answers come only from CODE HIRA's own data, cite it, and link to where you can check it. The Copilot can read but never change anything."
        actions={
          messages.length > 0 && (
            <Button onClick={reset} disabled={pending}>
              <MessageSquarePlus className="size-4" aria-hidden /> New conversation
            </Button>
          )
        }
      />

      <EngineBanner status={s} loading={status.loading} />

      <Card className="mt-6" title="Conversation" icon={Bot}>
        <div aria-live="polite" className="space-y-6">
          {restoring ? (
            <Skeleton className="h-40" />
          ) : messages.length === 0 ? (
            <Suggestions items={s?.suggestions} onPick={send} disabled={pending} />
          ) : (
            messages.map((m) => (m.role === "user" ? <UserBubble key={m.id} m={m} /> : <Answer key={m.id} m={m} />))
          )}
          {pending && (
            <div className="flex items-center gap-2 text-sm text-muted">
              <span className="relative flex size-2.5"><span className="absolute inline-flex size-full animate-ping rounded-full bg-accent/60" /><span className="relative inline-flex size-2.5 rounded-full bg-accent" /></span>
              Reading CODE HIRA data…
            </div>
          )}
          <div ref={endRef} />
        </div>

        {error && <div className="mt-4"><ErrorNote>{error}</ErrorNote></div>}

        <form onSubmit={onSubmit} className="mt-5 border-t border-line pt-4">
          <label htmlFor="copilot-q" className="sr-only">Your question</label>
          <div className="flex items-end gap-2 rounded-lg border border-line-strong bg-panel px-3 py-2 focus-within:border-accent">
            <textarea
              id="copilot-q"
              ref={inputRef}
              value={draft}
              onChange={(e) => setDraft(e.target.value.slice(0, MAX_LEN))}
              onKeyDown={onKey}
              rows={2}
              maxLength={MAX_LEN}
              placeholder="e.g. Why did the latest incident happen?"
              className="min-h-[44px] flex-1 resize-none bg-transparent py-1.5 text-[15px] text-ink outline-none placeholder:text-muted"
            />
            <Button type="submit" variant="primary" disabled={!draft.trim() || pending} busy={pending} ariaLabel="Send question">
              <ArrowUp className="size-4" aria-hidden />
            </Button>
          </div>
          <p className="mt-1.5 flex justify-between text-[11.5px] text-muted">
            <span>Enter to send · Shift+Enter for a new line</span>
            <span className="font-mono">{draft.length}/{MAX_LEN}</span>
          </p>
        </form>
      </Card>

      <Card className="mt-6" title="What the Copilot can and cannot do" icon={ShieldCheck}>
        <ul className="grid gap-3 text-sm text-ink-2 md:grid-cols-3">
          <li className="flex gap-2"><Eye className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />Reads live status, incidents and diagnoses, logs, metric history, recovery operations and the dependency map.</li>
          <li className="flex gap-2"><Lock className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />Has no tool that changes anything. Recoveries still need an operator&apos;s approval in the Recovery Centre.</li>
          <li className="flex gap-2"><FileSearch className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />Every answer cites the data it used. Citations to data it did not read are removed and flagged.</li>
        </ul>
      </Card>
    </>
  );
}

// ---------------------------------------------------------------- pieces
function EngineBanner({ status, loading }: { status: CopilotStatus | null; loading: boolean }) {
  if (!status) return loading ? <Skeleton className="h-16" /> : null;
  const b = status.daily_budget;
  return status.llm_configured ? (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-accent/30 bg-accent/5 px-4 py-3 text-sm text-ink-2">
      <Sparkles className="size-4 text-accent" aria-hidden />
      <span>Answers by <b className="text-ink">Claude</b> <span className="font-mono text-[12.5px]">({status.model})</span>, using read-only tools.</span>
      <span className="mono-label ml-auto text-muted">{b.used} of {b.limit} AI answers used today</span>
    </div>
  ) : (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line-strong bg-panel-2 px-4 py-3 text-sm text-ink-2">
      <Bot className="size-4 text-muted" aria-hidden />
      <span>
        <b className="text-ink">No AI key configured</b>: answers are built from templates over the same data, still with citations.
        Set <code className="font-mono text-[12.5px]">ANTHROPIC_API_KEY</code> on the backend to answer with Claude.
      </span>
    </div>
  );
}

function Suggestions({ items, onPick, disabled }: { items?: string[]; onPick: (q: string) => void; disabled: boolean }) {
  return (
    <div className="py-4 text-center">
      <p className="text-sm text-muted">Start with one of these, or type your own question below.</p>
      <div className="mt-4 flex flex-wrap justify-center gap-2">
        {(items ?? []).map((q) => (
          <button key={q} onClick={() => onPick(q)} disabled={disabled}
            className="rounded-full border border-line-strong bg-panel px-3.5 py-1.5 text-[13px] text-ink-2 transition-colors hover:border-accent hover:text-accent disabled:opacity-50">
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}

function UserBubble({ m }: { m: CopilotMessage }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] rounded-2xl rounded-br-md bg-ink px-4 py-2.5 text-[15px] text-panel">
        <p className="whitespace-pre-wrap break-words">{m.content}</p>
      </div>
    </div>
  );
}

function Answer({ m }: { m: CopilotMessage }) {
  const cites = new Map(m.citations.map((c) => [c.ref, c]));
  const claude = m.engine?.startsWith("claude:");
  const g = m.guardrails ?? {};
  return (
    <article className="max-w-[92%]">
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <Pill tone={claude ? "info" : "idle"} icon={claude ? Sparkles : Bot}>{claude ? `Claude · ${m.engine!.slice(7)}` : "Deterministic"}</Pill>
        <span className="mono-label text-muted">{clock(m.created_at)} · {(m.latency_ms / 1000).toFixed(1)} s</span>
      </div>
      <div className="space-y-2.5 text-[15px] leading-relaxed text-ink">{blocks(m.content, cites)}</div>

      {(g.uncited || (g.citations_removed?.length ?? 0) > 0 || g.action_claim_flagged || (m.fallback_reason && m.engine === "deterministic")) && (
        <ul className="mt-3 space-y-1 text-[12.5px] text-ink-2">
          {m.fallback_reason && m.engine === "deterministic" && (
            <li className="flex gap-1.5"><Bot className="mt-0.5 size-3.5 shrink-0 text-muted" aria-hidden />Answered without AI: {m.fallback_reason}.</li>
          )}
          {g.uncited && <li className="flex gap-1.5 text-warn"><TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />This answer cites none of the data it read; check it against the linked pages.</li>}
          {(g.citations_removed?.length ?? 0) > 0 && (
            <li className="flex gap-1.5 text-warn"><TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />Removed {g.citations_removed!.length} citation(s) to data that was never read ({g.citations_removed!.join(", ")}).</li>
          )}
          {g.action_claim_flagged && <li className="flex gap-1.5 text-warn"><TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />The answer claimed an action; CODE HIRA added a correction because the Copilot cannot act.</li>}
        </ul>
      )}

      {m.citations.length > 0 && (
        <div className="mt-3">
          <p className="mono-label mb-1.5 text-muted">Evidence</p>
          <div className="flex flex-wrap gap-1.5">
            {m.citations.map((c) => (
              <Link key={c.ref} href={c.link}
                className={cx("inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[12px] transition-colors hover:border-accent hover:text-accent",
                  c.cited ? "border-line-strong bg-panel text-ink-2" : "border-dashed border-line bg-panel-2 text-muted")}
                title={c.cited ? "Cited in the answer" : "Read but not cited"}>
                <span className="font-mono font-semibold">{c.ref}</span>{c.label}
              </Link>
            ))}
          </div>
        </div>
      )}

      {m.tools.length > 0 && (
        <details className="mt-2 text-[12.5px] text-muted">
          <summary className="cursor-pointer">Read-only tools used ({m.tools.length})</summary>
          <ul className="mt-1.5 space-y-1 font-mono text-[11.5px]">
            {m.tools.map((t, i) => (
              <li key={i} className={t.ok ? "text-ink-2" : "text-crit"}>
                {t.ok ? "✓" : "✕"} {t.name}({Object.entries(t.args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ")})
                {t.error && <span> · {t.error}</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}

// ---------------------------------------------------------------- tiny, safe text renderer (no HTML injection)
const INLINE = /(\[C\d{1,3}\]|\*\*[^*\n]+\*\*|`[^`\n]+`)/g;

function inline(text: string, cites: Map<string, CopilotCitation>): ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    const ref = /^\[(C\d{1,3})\]$/.exec(part)?.[1];
    if (ref) {
      const c = cites.get(ref);
      return c ? (
        <Link key={i} href={c.link} title={c.label}
          className="mx-0.5 inline-flex -translate-y-px items-center rounded border border-accent/40 bg-accent/5 px-1 font-mono text-[10.5px] font-semibold text-accent-deep no-underline hover:bg-accent/15">
          {ref}
        </Link>
      ) : null;
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2)
      return <code key={i} className="rounded bg-panel-2 px-1 py-0.5 font-mono text-[12.5px] text-ink-2">{part.slice(1, -1)}</code>;
    return part;
  });
}

function blocks(text: string, cites: Map<string, CopilotCitation>): ReactNode[] {
  const out: ReactNode[] = [];
  text.split(/\n{2,}/).forEach((block, bi) => {
    let list: { ordered: boolean; items: string[] } | null = null;
    const flush = (key: string) => {
      if (!list) return;
      const items = list.items.map((it, j) => <li key={j}>{inline(it, cites)}</li>);
      out.push(list.ordered
        ? <ol key={key} className="list-decimal space-y-1 pl-5">{items}</ol>
        : <ul key={key} className="list-disc space-y-1 pl-5">{items}</ul>);
      list = null;
    };
    block.split("\n").forEach((line, li) => {
      const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
      const num = /^\s*\d+[.)]\s+(.*)$/.exec(line);
      if (bullet || num) {
        const ordered = !!num;
        if (list && list.ordered !== ordered) flush(`${bi}-${li}-l`);
        list ??= { ordered, items: [] };
        list.items.push((bullet ?? num)![1]);
      } else if (line.trim()) {
        flush(`${bi}-${li}-l`);
        const h = /^#{1,4}\s+(.*)$/.exec(line);
        out.push(h
          ? <p key={`${bi}-${li}`} className="font-semibold text-ink">{inline(h[1], cites)}</p>
          : <p key={`${bi}-${li}`}>{inline(line, cites)}</p>);
      }
    });
    flush(`${bi}-end`);
  });
  return out;
}

