"use client";

import { Area, CartesianGrid, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { TrendMetric } from "@/lib/types";

// One metric: observed bucket averages (emerald area), the least-squares line (ink, dashed), the projection to the
// threshold when one is statistically defensible (ink, dotted), and the threshold (marigold, dashed). One y-axis.
const SERIES = "#16734a";
const INK = "#292a24";
const GRID = "#ebe3d3";
const AXIS = "#77766a";
const THRESH = "#b8801a";
const MONO = "var(--font-jetbrains-mono), ui-monospace, monospace";

const ts = (iso: string) => new Date(iso).getTime();

export function TrendChart({
  m,
  format,
  ceiling,
  seconds,
  height = 170,
}: {
  m: TrendMetric;
  format: (v: number) => string;
  /** Hard upper bound of the scale (100 for percentages). */
  ceiling?: number;
  seconds?: boolean;
  height?: number;
}) {
  const data = m.points.map((p) => ({ t: ts(p.ts), v: p.avg, max: p.max }));
  if (!data.length) return null;
  const end = Math.max(data[data.length - 1].t, ...m.projection.map((p) => ts(p.ts)));
  const top = Math.min(ceiling ?? Infinity, Math.max(...data.map((d) => d.max), m.threshold) * 1.15);
  const seg = (pts: { ts: string; value: number }[]) =>
    [{ x: ts(pts[0].ts), y: pts[0].value }, { x: ts(pts[1].ts), y: pts[1].value }] as const;
  const gid = `trend-${m.metric}`;

  return (
    <figure role="img" aria-label={`${m.label}: ${m.summary}`}>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 8, right: 10, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={SERIES} stopOpacity={0.16} />
                <stop offset="100%" stopColor={SERIES} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke={GRID} vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              scale="time"
              domain={[data[0].t, end]}
              tickFormatter={(t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}) })}
              tick={{ fill: AXIS, fontSize: 10.5, fontFamily: MONO }}
              axisLine={false}
              tickLine={false}
              minTickGap={40}
            />
            <YAxis
              width={48}
              domain={[0, top]}
              allowDataOverflow
              tick={{ fill: AXIS, fontSize: 10.5, fontFamily: MONO }}
              axisLine={false}
              tickLine={false}
              tickFormatter={(v) => format(v)}
            />
            <Tooltip
              cursor={{ stroke: AXIS, strokeWidth: 1 }}
              contentStyle={{ background: "#fffcf5", border: "1px solid #cbbfa6", borderRadius: 6, fontSize: 12, fontFamily: MONO }}
              labelStyle={{ color: AXIS }}
              itemStyle={{ color: INK }}
              labelFormatter={(t) => new Date(t as number).toLocaleTimeString()}
              formatter={(v, _n, item) => [`${format(Number(v))} avg · ${format(Number(item.payload.max))} max`, m.label]}
            />
            <ReferenceLine y={m.threshold} stroke={THRESH} strokeDasharray="4 4" strokeWidth={1}
              label={{ value: `threshold ${m.threshold_text}`, position: "insideTopRight", fill: THRESH, fontSize: 10.5, fontFamily: MONO }} />
            <Area type="monotone" dataKey="v" stroke={SERIES} strokeWidth={2} fill={`url(#${gid})`} isAnimationActive={false}
              dot={false} activeDot={{ r: 4, stroke: "#fffcf5", strokeWidth: 2 }} />
            {m.line.length === 2 && <ReferenceLine segment={seg(m.line)} stroke={INK} strokeWidth={1.5} strokeDasharray="6 3" ifOverflow="hidden" />}
            {m.projection.length === 2 && <ReferenceLine segment={seg(m.projection)} stroke={INK} strokeWidth={1.5} strokeDasharray="2 4" ifOverflow="hidden" />}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
