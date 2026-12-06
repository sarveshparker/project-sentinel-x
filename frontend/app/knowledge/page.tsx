"use client";

import { BookMarked, Calculator, History, Info, Layers, Lightbulb, Search, Sigma } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useState } from "react";
import { CheckList, SimilarRow, SuggestionCard } from "@/components/knowledge";
import { Button, Card, cx, Empty, ErrorNote, IncidentStatusBadge, PageHeader, Pill, Skeleton } from "@/components/ui";
import { usePoll, useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ACTION_LABEL, clock, duration, humanize, stamp } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { KnowledgeMethod, KnowledgeOverview, Runbook } from "@/lib/types";

export default function KnowledgePage() {
  return (
    <>
      <PageHeader
        n={sectionOf("/knowledge")}
        title="Knowledge"
        subtitle="What CODE HIRA has learned from past incidents: what went wrong, what was tried and what verification confirmed. Search it, find incidents like the one in front of you, and read the runbook. Past fixes are shown as evidence, re-checked against today's conditions, never as orders."
      />
      <Suspense fallback={<Skeleton className="h-96" />}>
        <KnowledgeView />
      </Suspense>
    </>
  );
}

function KnowledgeView() {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const q = params.get("q") ?? "";
  const ov = usePoll(() => api.knowledge(), 15000);

  const setParam = (key: string, value: string | null) => {
    const p = new URLSearchParams(params.toString());
    if (value) p.set(key, value);
    else p.delete(key);
    const s = p.toString();
    router.replace(s ? `${path}?${s}` : path, { scroll: false });
  };

  return (
    <div className="space-y-6">
      {ov.data && (
        <p className="flex items-start gap-2 rounded-md border border-line border-l-4 border-l-marigold bg-panel px-4 py-3 text-sm text-ink-2">
          <Info className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
          <span>{ov.data.method.caveat}</span>
        </p>
      )}
      <SearchBox key={q} initial={q} onSearch={(v) => setParam("q", v.trim() || null)} />
      {q && <SearchResults q={q} />}
      {ov.error && !ov.data && <ErrorNote>{ov.error}</ErrorNote>}
      <div className="grid gap-6 2xl:grid-cols-[minmax(0,1fr)_380px]">
        <section aria-label="Knowledge" className="min-w-0 space-y-6">
          <SimilarSection pick={(id) => setParam("id", String(id))} />
          {ov.data ? <Patterns o={ov.data} /> : <Skeleton className="h-64" />}
          <Runbooks />
        </section>
        <aside className="space-y-6">
          {ov.data && <Totals o={ov.data} />}
          {ov.data && <Method m={ov.data.method} />}
        </aside>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- search
function SearchBox({ initial, onSearch }: { initial: string; onSearch: (v: string) => void }) {
  const [v, setV] = useState(initial);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSearch(v.slice(0, 200));
  };
  return (
    <form role="search" onSubmit={submit} className="flex flex-wrap gap-2">
      <label htmlFor="kq" className="sr-only">Search past incidents and runbooks</label>
      <div className="relative min-w-0 flex-1">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden />
        <input id="kq" value={v} onChange={(e) => setV(e.target.value)} maxLength={200} autoComplete="off"
          placeholder="Search: memory leak, payments config, INC-0005, restart failed…"
          className="w-full rounded-md border border-line-strong bg-panel py-2.5 pl-9 pr-3 text-sm text-ink placeholder:text-muted focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25" />
      </div>
      <Button type="submit" variant="primary">Search</Button>
      {initial && <Button type="button" variant="ghost" onClick={() => { setV(""); onSearch(""); }}>Clear</Button>}
    </form>
  );
}

function SearchResults({ q }: { q: string }) {
  const r = usePoll(() => api.knowledgeSearch(q), 60000, [q]);
  const d = r.data?.query === q ? r.data : null;
  if (r.error && !d) return <ErrorNote>{r.error}</ErrorNote>;
  if (!d) return <Skeleton className="h-40" />;
  const none = !d.incidents.length && !d.runbooks.length;
  return (
    <Card title={`Results for “${q}”`} icon={Search}
      action={d.terms.length ? <>words searched: {d.terms.join(", ")}</> : d.incident_codes.length ? "incident code" : "no searchable words"}>
      {none ? (
        <Empty title="Nothing matches">
          {d.terms.length || d.incident_codes.length
            ? `None of the ${d.searched} stored incidents or the runbooks contain these words.`
            : "Common words like “what”, “fixed” or “before” are ignored. Try a symptom, a cause or an incident code."}
        </Empty>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
          <div className="min-w-0">
            <h3 className="mono-label mb-2 text-muted">Incidents · {d.incident_total} of {d.searched}</h3>
            {d.incidents.length ? (
              <ul className="space-y-2">
                {d.incidents.map((h) => (
                  <li key={h.id} className="rounded-md border border-line p-3">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <Link href={`/knowledge?id=${h.id}`} className="font-mono text-sm font-semibold text-accent hover:underline">{h.code}</Link>
                      <span className="min-w-0 flex-1 text-sm font-semibold text-ink">{h.title}</span>
                      <IncidentStatusBadge status={h.status} />
                    </div>
                    <p className="mt-1 text-sm text-ink-2">{h.category_label} · {h.outcome_label} · {stamp(h.detected_at)}</p>
                    {h.root_cause && <p className="mt-1 text-sm text-ink-2">{h.root_cause}</p>}
                    <p className="mt-1.5 flex flex-wrap gap-1.5 text-xs text-muted">
                      matched:{" "}
                      {h.matched.map((m) => <span key={m} className="rounded bg-marigold/25 px-1.5 font-mono text-ink">{m}</span>)}
                    </p>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-ink-2">No incident matches.</p>}
          </div>
          <div>
            <h3 className="mono-label mb-2 text-muted">Runbooks</h3>
            {d.runbooks.length ? (
              <ul className="space-y-2">
                {d.runbooks.map((rb) => (
                  <li key={rb.category} className="rounded-md border border-line p-3 text-sm">
                    <a href={`#runbook-${rb.category}`} className="font-semibold text-accent hover:underline">{rb.title}</a>
                    <p className="mt-1 text-xs text-muted">matched: {rb.matched.join(", ")}</p>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-ink-2">No runbook matches.</p>}
          </div>
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- similar incidents + suggestions
function SimilarSection({ pick }: { pick: (id: number) => void }) {
  const params = useSearchParams();
  const { data } = useSharedPoll("incidents:all:30", () => api.incidents("all", 30), 3000);
  const list = data?.incidents ?? [];
  const fromUrl = Number(params.get("id")) || null;
  const active = ["open", "investigating", "awaiting_approval", "recovering", "verifying", "recovery_failed", "rejected"];
  const id = fromUrl ?? (list.find((i) => active.includes(i.status)) ?? list[0])?.id ?? null;

  if (data && !list.length) {
    return <Card title="Similar incidents" icon={Layers}><Empty title="No incidents yet">Knowledge grows from incidents CODE HIRA has handled. Run a simulation in the Failure Injection Lab.</Empty></Card>;
  }
  return (
    <Card title="Similar incidents and what worked" icon={Layers}
      action={
        <label className="flex items-center gap-2">
          <span>Incident</span>
          <select value={id ?? ""} onChange={(e) => pick(Number(e.target.value))}
            className="max-w-[16rem] rounded border border-line-strong bg-panel px-2 py-1 text-xs text-ink">
            {fromUrl && !list.some((i) => i.id === fromUrl) && <option value={fromUrl}>INC-{String(fromUrl).padStart(4, "0")}</option>}
            {list.map((i) => <option key={i.id} value={i.id}>{i.code} · {i.title.slice(0, 40)}</option>)}
          </select>
        </label>
      }>
      {id ? <SimilarView key={id} id={id} /> : <Skeleton className="h-48" />}
    </Card>
  );
}

function SimilarView({ id }: { id: number }) {
  const r = usePoll(() => api.knowledgeSimilar(id), 10000, [id]);
  const d = r.data?.incident.id === id ? r.data : null;
  if (r.error && !d) return <ErrorNote>{r.error}</ErrorNote>;
  if (!d) return <Skeleton className="h-48" />;
  const inc = d.incident;
  const open = !["recovered", "auto_resolved"].includes(inc.status);
  return (
    <div className="space-y-5">
      <div className="rounded-md bg-panel-2/60 p-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Link href={`/incidents/${inc.id}`} className="font-mono text-sm font-semibold text-accent hover:underline">{inc.code}</Link>
          <span className="min-w-0 flex-1 font-semibold text-ink">{inc.title}</span>
          <IncidentStatusBadge status={inc.status} />
        </div>
        <p className="mt-1 text-sm text-ink-2">
          {inc.category_label} · signals: {inc.signal_labels.join(", ") || "—"} · {inc.outcome_label}
        </p>
        {inc.root_cause && <p className="mt-1 text-sm text-ink-2">{inc.root_cause}</p>}
      </div>

      <div>
        <h3 className="mono-label mb-1 flex items-center gap-2 text-ink"><Lightbulb className="size-3.5 text-accent" aria-hidden />Suggested actions, checked now</h3>
        <p className="mb-3 text-xs text-muted">
          From verified recoveries of similar incidents and the {inc.category ? `${inc.category_label.toLowerCase()} ` : ""}runbook.
          Each is re-checked against this incident, its current diagnosis, the allowlist, the running release and the agent
          as of {clock(d.computed_at)}.{" "}
          {open && <>To act, use the <Link href={`/incidents/${inc.id}`} className="text-accent hover:underline">incident&apos;s Recovery panel</Link>; nothing here can approve or run an action.</>}
        </p>
        {d.suggestions.length ? (
          <div className="grid gap-3 xl:grid-cols-2">{d.suggestions.map((s) => <SuggestionCard key={s.action} s={s} />)}</div>
        ) : (
          <p className="text-sm text-ink-2">No suggestion: no similar incident had a verified recovery and this incident has no diagnosed category yet.</p>
        )}
      </div>

      <div>
        <h3 className="mono-label mb-2 text-ink">Most similar incidents · {d.similar.length}</h3>
        {d.similar.length ? (
          <ul className="space-y-2">{d.similar.map((s) => <SimilarRow key={s.id} r={s} />)}</ul>
        ) : (
          <p className="text-sm text-ink-2">No other incident scores {d.method.levels.weak} or more out of 100 ({d.searched} searched).</p>
        )}
      </div>

      {d.runbook && (
        <details className="rounded-md border border-line p-4">
          <summary className="cursor-pointer font-semibold text-ink">Runbook: {d.runbook.title} <span className="font-mono text-xs font-normal text-muted">v{d.runbook.version}</span></summary>
          <div className="mt-3"><RunbookBody rb={d.runbook} /></div>
        </details>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- patterns
function Patterns({ o }: { o: KnowledgeOverview }) {
  return (
    <Card title="Failure patterns" icon={History} action={`${o.searched} incidents`}>
      {!o.patterns.length ? <Empty title="No incidents yet">Patterns appear after the first incidents.</Empty> : (
        <ul className="divide-y divide-line">
          {o.patterns.map((p) => (
            <li key={p.category} className="grid gap-2 py-3 first:pt-0 last:pb-0 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)]">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-ink">{p.label}</span>
                  {p.repeated && <Pill tone="warn">Repeated</Pill>}
                </div>
                <p className="mt-0.5 text-sm text-ink-2">
                  {p.count} incident{p.count === 1 ? "" : "s"}, {p.last_7_days} in 7 days · latest{" "}
                  <Link href={`/knowledge?id=${p.last_id}`} className="font-mono text-accent hover:underline">{p.last_code}</Link>
                </p>
              </div>
              <div className="min-w-0 text-sm">
                <span className="mono-label text-muted">Signals</span>
                <p className="text-ink-2">{p.signal_patterns.map((s) => `${s.signals.join(" + ")} (${s.count})`).join("; ") || "—"}</p>
              </div>
              <div className="min-w-0 text-sm">
                <span className="mono-label text-muted">What ran</span>
                {p.actions.length ? (
                  <ul className="text-ink-2">
                    {p.actions.map((a) => (
                      <li key={a.action}>{ACTION_LABEL[a.action] ?? a.label}: <span className="text-ok">{a.verified} verified</span>{a.failed ? <>, <span className="text-high">{a.failed} failed</span></> : null}</li>
                    ))}
                  </ul>
                ) : <p className="text-ink-2">No action ran</p>}
                <p className="text-xs text-muted">median time to verified recovery: {p.median_recovery_s != null ? duration(p.median_recovery_s) : "—"}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- runbooks
function Runbooks() {
  const r = usePoll(() => api.runbooks(), 300000);
  if (r.error && !r.data) return <ErrorNote>{r.error}</ErrorNote>;
  if (!r.data) return <Skeleton className="h-40" />;
  return (
    <Card title="Runbooks" icon={BookMarked} action={`version ${r.data.version}`}>
      <p className="mb-3 text-sm text-ink-2">
        One procedure per failure category, kept with the code and reviewed like it. Steps point to CODE HIRA&apos;s own
        pages; there are no commands to copy, and every action goes through approval.
      </p>
      <div className="space-y-2">
        {r.data.runbooks.map((rb) => (
          <details key={rb.category} id={`runbook-${rb.category}`} className="scroll-mt-24 rounded-md border border-line p-3 target:border-accent">
            <summary className="cursor-pointer">
              <span className="font-semibold text-ink">{rb.title}</span>
              <span className="ml-2 text-sm text-muted">{rb.symptoms[0]}</span>
            </summary>
            <div className="mt-3"><RunbookBody rb={rb} /></div>
          </details>
        ))}
      </div>
    </Card>
  );
}

function RunbookBody({ rb }: { rb: Runbook }) {
  const section = (title: string, items: string[]) => (
    <div>
      <h4 className="mono-label mb-1 text-muted">{title}</h4>
      <ul className="list-disc space-y-0.5 pl-5 text-sm text-ink-2">{items.map((t) => <li key={t}>{t}</li>)}</ul>
    </div>
  );
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {section("Symptoms", rb.symptoms)}
      {section("Check first", rb.checks)}
      <div className="md:col-span-2">
        <h4 className="mono-label mb-1 text-muted">Actions</h4>
        <ul className="space-y-1.5 text-sm">
          {rb.actions.map((a) => (
            <li key={a.action} className="text-ink-2">
              <span className="font-semibold text-ink">{ACTION_LABEL[a.action] ?? humanize(a.action)}</span>{" "}
              <span className="font-mono text-xs text-muted">{a.action}</span>: {a.when} {a.why}
            </li>
          ))}
        </ul>
      </div>
      {section("Verified when", rb.verification)}
      {section("Cautions", rb.cautions)}
    </div>
  );
}

// ---------------------------------------------------------------- aside
function Totals({ o }: { o: KnowledgeOverview }) {
  const t = o.totals;
  const rows: [string, number][] = [
    ["Incidents in the knowledge base", t.incidents],
    ["Ended in a verified recovery", t.verified_recoveries],
    ["Back to normal without a verified action", t.auto_resolved],
    ["Still active", t.active],
    ["Recovery actions that ran", t.actions_run],
    ["of which verification passed", t.verification_passed],
    ["of which verification failed", t.verification_failed],
  ];
  return (
    <Card title="What is stored" icon={Sigma} action={`computed ${clock(o.computed_at)}`}>
      <dl className="space-y-1.5 text-sm">
        {rows.map(([k, v], i) => (
          <div key={k} className={cx("flex justify-between gap-3", i >= 5 && "pl-4 text-muted")}>
            <dt className={i >= 5 ? "" : "text-ink-2"}>{k}</dt>
            <dd className="font-mono text-ink">{v}</dd>
          </div>
        ))}
      </dl>
      {o.not_searched > 0 && <p className="mt-3 text-xs text-muted">{o.not_searched} older incidents are not searched.</p>}
      <p className="mt-3 text-xs text-muted">Stored in CODE HIRA&apos;s database; on a host without a persistent database it starts empty after a restart.</p>
    </Card>
  );
}

function Method({ m }: { m: KnowledgeMethod }) {
  return (
    <Card title="How it works" icon={Calculator}>
      <div className="space-y-4 text-sm text-ink-2">
        <div><h4 className="font-semibold text-ink">Search</h4><p>{m.search}</p></div>
        <div>
          <h4 className="font-semibold text-ink">Similarity (100 points)</h4>
          <ul className="mt-1 space-y-1">
            {m.similarity.map((f) => <li key={f.label}><span className="font-mono text-ink">max {f.max}</span> {f.label}: {f.rule}</li>)}
          </ul>
          <p className="mt-1 text-xs text-muted">Strong ≥ {m.levels.strong}, partial ≥ {m.levels.partial}, shown from {m.levels.weak}.</p>
        </div>
        <div><h4 className="font-semibold text-ink">What counts as a success</h4><p>{m.success}</p></div>
        <div>
          <h4 className="font-semibold text-ink">Checks on every suggestion</h4>
          <CheckList checks={m.validation.map((v, i) => ({ name: `${i + 1}`, result: "info", detail: v }))} />
        </div>
      </div>
    </Card>
  );
}
