"use client";

import { Calculator, GitBranch, ListOrdered, Network, Radar } from "lucide-react";
import { type KeyboardEvent, useMemo, useState } from "react";
import { Card, cx, Empty, ErrorNote, KV, PageHeader, Pill, Skeleton, StatusBadge } from "@/components/ui";
import { usePoll, useSharedPoll } from "@/hooks/usePoll";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";
import { sectionOf } from "@/lib/nav";
import type { ImpactEdge, ImpactGraph, ImpactNode, ImpactRelation, ImpactStatus } from "@/lib/types";

// ---------------------------------------------------------------- layout
// A fixed, hand-placed layout: consumers on the left, what they rely on to the right, the monitored storefront on
// top and the CODE HIRA platform below. Fixed positions keep the map stable between polls (no jumping nodes).
const W = 200;
const H = 64;
const POS: Record<string, [number, number]> = {
  prometheus: [30, 30],
  "shopfront-api": [30, 180],
  catalog: [320, 70],
  checkout: [320, 180],
  "session-cache": [320, 290],
  "payments-provider": [610, 70],
  "orders-db": [610, 180],
  "worker-pool": [610, 290],
  "sentinel-recovery-agent": [30, 420],
  "sentinel-control-plane": [320, 420],
  "sentinel-database": [610, 420],
};
const VIEW_W = 840;
const LANE_SPLIT = 385;

const STATUS: Record<ImpactStatus, { stroke: string; fill: string; mark: string; dash?: string }> = {
  healthy: { stroke: "var(--color-ok)", fill: "var(--color-panel)", mark: "✓" },
  degraded: { stroke: "var(--color-high)", fill: "color-mix(in srgb, var(--color-high) 8%, var(--color-panel))", mark: "▲" },
  down: { stroke: "var(--color-crit)", fill: "color-mix(in srgb, var(--color-crit) 10%, var(--color-panel))", mark: "✕" },
  unknown: { stroke: "var(--color-line-strong)", fill: "var(--color-panel-2)", mark: "?", dash: "5 4" },
};

/** Place every node: known ids at their fixed spot, anything new the backend adds in extra rows underneath. */
function place(nodes: ImpactNode[]) {
  const pos: Record<string, [number, number]> = {};
  let extra = 0;
  for (const n of nodes) {
    if (POS[n.id]) pos[n.id] = POS[n.id];
    else {
      pos[n.id] = [30 + (extra % 3) * 290, 530 + Math.floor(extra / 3) * 110];
      extra++;
    }
  }
  const height = extra ? 530 + Math.ceil(extra / 3) * 110 : 510;
  return { pos, height };
}

/** Where the line from the centre of one box towards a point leaves that box (plus a gap for the arrowhead). */
function exit(cx: number, cy: number, tx: number, ty: number, pad: number): [number, number] {
  const dx = tx - cx;
  const dy = ty - cy;
  const sx = dx === 0 ? Infinity : (W / 2 + pad) / Math.abs(dx);
  const sy = dy === 0 ? Infinity : (H / 2 + pad) / Math.abs(dy);
  const s = Math.min(sx, sy);
  return [cx + dx * s, cy + dy * s];
}

/** Everything reachable from `start` over depends_on edges, in one direction. Mirrors the backend traversal. */
function reach(start: string, edges: ImpactEdge[], dir: "up" | "down") {
  const seen = new Set<string>();
  const queue = [start];
  while (queue.length) {
    const cur = queue.shift()!;
    for (const e of edges) {
      if (e.kind !== "depends_on") continue;
      const [from, to] = dir === "up" ? [e.source, e.target] : [e.target, e.source];
      if (from === cur && to !== start && !seen.has(to)) {
        seen.add(to);
        queue.push(to);
      }
    }
  }
  return seen;
}

// ---------------------------------------------------------------- page
export default function ImpactPage() {
  const g = useSharedPoll("impact", api.impact, 3000);
  const [picked, setPicked] = useState<string | null>(null);
  const graph = g.data;
  const sel = picked ?? graph?.analysis.origins[0]?.id ?? "shopfront-api";

  return (
    <>
      <PageHeader
        n={sectionOf("/impact")}
        title="Impact"
        subtitle="How the parts of the monitored storefront and of CODE HIRA depend on each other, with live health. Every connection is a real call in the code; anything without fresh telemetry is shown as unknown, never guessed."
      />
      {g.error && <div className="mb-6"><ErrorNote>{g.error}</ErrorNote></div>}

      {!graph ? (
        g.loading ? <Skeleton className="h-[520px]" /> : <Card><Empty icon={Network} title="No dependency data">The backend did not return the dependency map.</Empty></Card>
      ) : (
        <>
          <Analysis graph={graph} onPick={setPicked} />
          <div className="mt-6 grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
            <Card title="Dependency map" icon={GitBranch} action={<span className="mono-label text-muted">updated {ago(graph.generated_at)}</span>}>
              <Legend />
              <Graph graph={graph} sel={sel} onPick={setPicked} />
              <p className="mt-3 text-[12.5px] text-muted">Arrows point from a component to what it relies on. Select a component (click, or Tab then Enter) to trace it; hover a line to see the code that creates it.</p>
            </Card>
            <Details id={sel} graph={graph} onPick={setPicked} />
          </div>
          <ComponentTable graph={graph} sel={sel} onPick={setPicked} />
          <ScoreNote weights={graph.weights} />
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------- analysis
function Analysis({ graph, onPick }: { graph: ImpactGraph; onPick: (id: string) => void }) {
  const a = graph.analysis;
  const label = (id: string) => graph.nodes.find((n) => n.id === id)?.label ?? id;
  const bad = a.origins.length > 0 || a.symptoms.length > 0;
  return (
    <Card title="Where to look first" icon={ListOrdered} tone={a.origins.some((o) => o.status === "down") ? "crit" : bad ? "attention" : undefined}>
      <p className="text-[15px] font-medium text-ink">{a.summary}</p>
      {a.origins.length > 0 && (
        <ol className="mt-4 space-y-3">
          {a.origins.map((o) => (
            <li key={o.id} className="flex gap-3">
              <span className="metric mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-ink text-[13px] text-panel">{o.rank}</span>
              <div className="min-w-0">
                <button onClick={() => onPick(o.id)} className="font-semibold text-ink underline decoration-line-strong underline-offset-4 hover:decoration-accent">
                  {label(o.id)}
                </button>{" "}
                <StatusBadge status={o.status} /> <span className="mono-label text-muted">impact score {o.score}</span>
                <p className="mt-1 text-sm text-ink-2">{o.recommendation}</p>
              </div>
            </li>
          ))}
        </ol>
      )}
      {a.symptoms.length > 0 && (
        <div className="mt-4 border-t border-line pt-3 text-sm text-ink-2">
          <p className="mono-label mb-1.5 text-muted">Probably symptoms, not causes</p>
          <ul className="space-y-1">
            {a.symptoms.map((s) => (
              <li key={s.id}>
                <span className="font-semibold text-ink">{label(s.id)}</span> is {s.status}, explained by{" "}
                {s.explained_by.map(label).join(", ")} (unhealthy and relied on).
              </li>
            ))}
          </ul>
        </div>
      )}
      {a.unknown.length > 0 && (
        <p className="mt-4 text-[12.5px] text-muted">
          No current data for: {a.unknown.map(label).join(", ")}. These are left out of the analysis rather than assumed healthy.
        </p>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- graph
function Legend() {
  const line = (dash: string | undefined, color: string, w = 2) => (
    <svg width="34" height="10" aria-hidden className="shrink-0">
      <line x1="1" y1="5" x2="33" y2="5" stroke={color} strokeWidth={w} strokeDasharray={dash} />
    </svg>
  );
  return (
    <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-[12px] text-ink-2">
      <span className="flex items-center gap-2">{line(undefined, "var(--color-ink-2)")}Hard dependency (fails with it)</span>
      <span className="flex items-center gap-2">{line("6 4", "var(--color-ink-2)")}Soft (degrades)</span>
      <span className="flex items-center gap-2">{line("1.5 4", "var(--color-muted)", 1.5)}Monitors (visibility only)</span>
      <span className="flex items-center gap-3 font-mono text-[11.5px]">
        <span><b className="text-ok">✓</b> healthy</span>
        <span><b className="text-high">▲</b> degraded</span>
        <span><b className="text-crit">✕</b> down</span>
        <span><b className="text-muted">?</b> unknown</span>
      </span>
    </div>
  );
}

function Graph({ graph, sel, onPick }: { graph: ImpactGraph; sel: string; onPick: (id: string) => void }) {
  const { pos, height } = useMemo(() => place(graph.nodes), [graph.nodes]);
  const up = useMemo(() => reach(sel, graph.edges, "up"), [sel, graph.edges]);
  const down = useMemo(() => reach(sel, graph.edges, "down"), [sel, graph.edges]);
  const related = new Set([sel, ...up, ...down]);

  const edgeOn = (e: ImpactEdge) =>
    e.kind === "monitors"
      ? e.source === sel || e.target === sel
      : ((e.source === sel || up.has(e.source)) && up.has(e.target)) || ((e.target === sel || down.has(e.target)) && down.has(e.source));

  const key = (e: KeyboardEvent, id: string) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onPick(id);
    }
  };

  return (
    <div className="-mx-1 overflow-x-auto px-1">
      <svg viewBox={`0 0 ${VIEW_W} ${height}`} className="h-auto w-full min-w-[640px]" role="group" aria-label="Dependency map">
        <defs>
          {[
            ["arr", "var(--color-ink-2)"],
            ["arr-mon", "var(--color-muted)"],
            ["arr-on", "var(--color-accent)"],
          ].map(([id, c]) => (
            <marker key={id} id={id} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" fill={c} />
            </marker>
          ))}
        </defs>

        <line x1="0" x2={VIEW_W} y1={LANE_SPLIT} y2={LANE_SPLIT} stroke="var(--color-line)" strokeDasharray="2 5" />
        <text x={VIEW_W - 4} y="16" textAnchor="end" className="fill-muted font-mono text-[10.5px] uppercase tracking-[0.1em]">Monitored storefront</text>
        <text x={VIEW_W - 4} y={LANE_SPLIT + 18} textAnchor="end" className="fill-muted font-mono text-[10.5px] uppercase tracking-[0.1em]">CODE HIRA platform</text>

        {graph.edges.map((e) => {
          const a = pos[e.source];
          const b = pos[e.target];
          if (!a || !b) return null;
          const [acx, acy, bcx, bcy] = [a[0] + W / 2, a[1] + H / 2, b[0] + W / 2, b[1] + H / 2];
          // Two edges between the same pair (agent ⇄ control plane): offset them so both stay visible.
          const twin = graph.edges.some((o) => o.source === e.target && o.target === e.source);
          const len = Math.hypot(bcx - acx, bcy - acy) || 1;
          const off = twin ? (e.source < e.target ? 7 : -7) : 0;
          const [ox, oy] = [(-(bcy - acy) / len) * off, ((bcx - acx) / len) * off];
          const [x1, y1] = exit(acx + ox, acy + oy, bcx + ox, bcy + oy, 2);
          const [x2, y2] = exit(bcx + ox, bcy + oy, acx + ox, acy + oy, 5);
          const on = edgeOn(e);
          const mon = e.kind === "monitors";
          return (
            <g key={`${e.source}>${e.target}`} opacity={on ? 1 : 0.28} className="transition-opacity">
              <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="transparent" strokeWidth={12}>
                <title>{`${e.source} → ${e.target} (${mon ? "monitors" : `${e.strength} dependency`}): ${e.evidence}`}</title>
              </line>
              <line
                x1={x1} y1={y1} x2={x2} y2={y2}
                stroke={on && !mon ? "var(--color-accent)" : mon ? "var(--color-muted)" : "var(--color-ink-2)"}
                strokeWidth={mon ? 1.5 : 2}
                strokeDasharray={mon ? "1.5 4" : e.strength === "soft" ? "6 4" : undefined}
                strokeLinecap="round"
                markerEnd={`url(#${on && !mon ? "arr-on" : mon ? "arr-mon" : "arr"})`}
                pointerEvents="none"
              />
            </g>
          );
        })}

        {graph.nodes.map((n) => {
          const p = pos[n.id];
          const s = STATUS[n.status] ?? STATUS.unknown;
          const isSel = n.id === sel;
          return (
            <g
              key={n.id}
              transform={`translate(${p[0]} ${p[1]})`}
              role="button"
              tabIndex={0}
              aria-pressed={isSel}
              aria-label={`${n.label}: ${n.status}, ${n.criticality} criticality`}
              onClick={() => onPick(n.id)}
              onKeyDown={(e) => key(e, n.id)}
              opacity={related.has(n.id) ? 1 : 0.45}
              className="group cursor-pointer outline-none transition-opacity"
            >
              <rect x="-5" y="-5" width={W + 10} height={H + 10} rx="12" fill="none" stroke="var(--color-accent)" strokeWidth="2"
                className={cx("transition-opacity", isSel ? "opacity-100" : "opacity-0 group-focus-visible:opacity-100")} />
              <rect width={W} height={H} rx="9" fill={s.fill} stroke={s.stroke} strokeWidth={n.status === "unknown" ? 1.5 : 2} strokeDasharray={s.dash} />
              <text x="14" y="26" className="fill-ink text-[13.5px] font-semibold">{n.label}</text>
              <text x="14" y="47" className="font-mono text-[11px] uppercase tracking-[0.05em]">
                <tspan fill={s.stroke === "var(--color-line-strong)" ? "var(--color-muted)" : s.stroke} fontWeight="700">{s.mark} {n.status}</tspan>
                <tspan fill="var(--color-muted)"> · {n.criticality}</tspan>
              </text>
              {n.customer_facing && (
                <text x={W - 12} y="47" textAnchor="end" className="fill-muted text-[11px]" aria-hidden>
                  <title>Customer-facing</title>◉
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

// ---------------------------------------------------------------- details
function Details({ id, graph, onPick }: { id: string; graph: ImpactGraph; onPick: (id: string) => void }) {
  const d = usePoll(() => api.impactNode(id), 5000, [id]);
  const detail = d.data?.node.id === id ? d.data : null;
  const label = (x: string) => graph.nodes.find((n) => n.id === x)?.label ?? x;

  if (!detail)
    return (
      <Card title="Component" icon={Radar}>
        {d.error ? <ErrorNote>{d.error}</ErrorNote> : <Skeleton className="h-[420px]" />}
      </Card>
    );

  const { node, upstream, downstream, blast_radius: br, edges } = detail;
  const rel = (rows: ImpactRelation[], empty: string) =>
    rows.length === 0 ? (
      <p className="text-sm text-muted">{empty}</p>
    ) : (
      <ul className="space-y-1.5">
        {rows.map((r) => (
          <li key={r.id} className="flex items-center justify-between gap-2 text-sm">
            <button onClick={() => onPick(r.id)} className="truncate text-left text-ink underline decoration-line-strong underline-offset-4 hover:decoration-accent">
              {r.label ?? label(r.id)}
            </button>
            <span className="flex shrink-0 items-center gap-1.5">
              <span className="mono-label text-muted">{r.strength}{r.depth > 1 ? ` · ${r.depth} hops` : ""}</span>
              <StatusBadge status={r.status ?? "unknown"} />
            </span>
          </li>
        ))}
      </ul>
    );

  return (
    <Card title={node.label} icon={Radar} tone={node.status === "down" ? "crit" : node.status === "degraded" ? "attention" : undefined}>
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={node.status} />
        <Pill tone="idle">{node.criticality}</Pill>
        {node.customer_facing && <Pill tone="info">customer-facing</Pill>}
      </div>
      <p className="mt-3 text-sm text-ink-2">{node.detail || "No detail reported."}</p>
      <dl className="mt-3">
        <KV k="If it fails" v={<span className="font-sans text-ink-2">{node.business}</span>} />
        <KV k="Impact score" v={node.impact_score} />
        {Object.entries(node.metrics).map(([k, v]) => (
          <KV key={k} k={k.replaceAll("_", " ")} v={v == null ? "—" : Math.round(v * 100) / 100} />
        ))}
      </dl>

      <h3 className="mono-label mt-5 mb-2 text-muted">Relies on (upstream)</h3>
      {rel(upstream, "Nothing: this component has no dependencies in the map.")}

      <h3 className="mono-label mt-5 mb-2 text-muted">Relied on by (downstream)</h3>
      {rel(downstream, "Nothing depends on it.")}

      <div className="mt-5 rounded-md border border-line bg-panel-2 p-3">
        <h3 className="mono-label mb-2 text-muted">If {node.label} failed</h3>
        <p className="text-sm text-ink-2">
          {br.affected.length === 0 && br.at_risk.length === 0
            ? "No other component would be affected."
            : `${br.affected.length} component(s) would fail with it${br.at_risk.length ? `, ${br.at_risk.length} would degrade` : ""}.`}
          {br.customer_facing ? " Customers would notice." : " Internal only: customers would not notice directly."}
        </p>
        {br.affected.length > 0 && <p className="mt-2 text-sm"><span className="text-muted">Fails: </span>{br.affected.map((r) => label(r.id)).join(", ")}</p>}
        {br.at_risk.length > 0 && <p className="mt-1 text-sm"><span className="text-muted">Degrades: </span>{br.at_risk.map((r) => label(r.id)).join(", ")}</p>}
        {br.unaffected_healthy.length > 0 && (
          <p className="mt-1 text-sm"><span className="text-muted">Keeps working: </span>{br.unaffected_healthy.map(label).join(", ")}</p>
        )}
      </div>

      {edges.length > 0 && (
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer font-semibold text-ink-2">Evidence for these connections ({edges.length})</summary>
          <ul className="mt-2 space-y-2">
            {edges.map((e) => (
              <li key={`${e.source}>${e.target}`} className="text-[12.5px] text-ink-2">
                <span className="font-semibold">{label(e.source)} → {label(e.target)}</span>{" "}
                <span className="mono-label text-muted">{e.kind === "monitors" ? "monitors" : e.strength}</span>
                <p className="font-mono text-[11.5px] text-muted">{e.evidence}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- table view
function ComponentTable({ graph, sel, onPick }: { graph: ImpactGraph; sel: string; onPick: (id: string) => void }) {
  const rows = [...graph.nodes].sort((a, b) => b.impact_score - a.impact_score || a.label.localeCompare(b.label));
  return (
    <Card title="All components" icon={Network} className="mt-6">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[620px] text-left text-sm">
          <thead>
            <tr className="mono-label border-b border-line text-muted">
              <th className="py-2 pr-3 font-normal">Component</th>
              <th className="py-2 pr-3 font-normal">Status</th>
              <th className="py-2 pr-3 font-normal">Criticality</th>
              <th className="py-2 pr-3 text-right font-normal">Impact score</th>
              <th className="py-2 font-normal">Current detail</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((n) => (
              <tr key={n.id} className={cx("border-b border-line/70 last:border-0", n.id === sel && "bg-accent/5")}>
                <td className="py-2 pr-3">
                  <button onClick={() => onPick(n.id)} className="font-semibold text-ink underline decoration-line-strong underline-offset-4 hover:decoration-accent">
                    {n.label}
                  </button>
                </td>
                <td className="py-2 pr-3"><StatusBadge status={n.status} /></td>
                <td className="py-2 pr-3 text-ink-2">{n.criticality}</td>
                <td className="metric py-2 pr-3 text-right">{n.impact_score}</td>
                <td className="py-2 text-[12.5px] text-muted">{n.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ScoreNote({ weights }: { weights: Record<string, number> }) {
  return (
    <Card title="How the impact score is calculated" icon={Calculator} className="mt-6">
      <p className="text-sm text-ink-2">
        Impact score = the component&apos;s own criticality weight × 2, plus the weight of every component that depends on
        it (× 2 when it would fail with it, × 1 when it would only degrade), plus 5 if customers use it directly. Weights:{" "}
        {Object.entries(weights).map(([k, v], i) => (
          <span key={k}>{i > 0 && ", "}{k} <b className="font-mono">{v}</b></span>
        ))}
        . The same inputs always give the same score; it ranks where to look first and is not a prediction.
      </p>
    </Card>
  );
}
