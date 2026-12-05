"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { HistoryPoint } from "@/lib/types";

// Single-series charts: one metric, one axis, one series colour (cyan), threshold as a dashed rule.
const SERIES = "#22d3ee";
const GRID = "#1f2b47";
const AXIS = "#7d8db0";
const THRESH = "#eab308";

export function MetricChart({
  points,
  metric,
  label,
  threshold,
  format,
  axisFormat,
  domainMax,
  height = 170,
}: {
  points: HistoryPoint[];
  metric: keyof HistoryPoint;
  label: string;
  threshold?: number;
  format: (v: number) => string;
  axisFormat?: (v: number) => string;
  domainMax?: number;
  height?: number;
}) {
  const data = points.map((p) => ({ t: new Date(p.ts).getTime(), v: p[metric] as number | null }));
  const gid = `g-${String(metric)}`;
  // A11Y-001: a screen-reader summary of what the chart shows (latest value against the threshold).
  const latest = [...data].reverse().find((d) => d.v != null)?.v;
  const summary = [
    `${label} over time`,
    latest == null ? "no current value" : `current ${format(latest)}`,
    threshold == null ? null : `threshold ${format(threshold)}`,
    latest == null || threshold == null ? null : latest > threshold ? "above threshold" : "within threshold",
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <figure role="img" aria-label={summary}>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={SERIES} stopOpacity={0.28} />
                <stop offset="100%" stopColor={SERIES} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke={GRID} strokeDasharray="0" vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              scale="time"
              domain={["dataMin", "dataMax"]}
              tickFormatter={(t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              tick={{ fill: AXIS, fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              minTickGap={40}
            />
            <YAxis
              width={48}
              tick={{ fill: AXIS, fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              tickFormatter={(v) => (axisFormat ?? format)(v)}
              domain={[0, domainMax ?? ((max: number) => Math.max(max * 1.15, (threshold ?? 0) * 1.15, 1))]}
              allowDataOverflow={false}
            />
            <Tooltip
              cursor={{ stroke: AXIS, strokeWidth: 1 }}
              contentStyle={{ background: "#0f1629", border: "1px solid #2b3a5c", borderRadius: 8, fontSize: 12 }}
              labelStyle={{ color: "#b4c0d6" }}
              itemStyle={{ color: "#e6edf7" }}
              labelFormatter={(t) => new Date(t as number).toLocaleTimeString()}
              formatter={(v) => [v == null ? "—" : format(Number(v)), label]}
            />
            {threshold != null && (
              <ReferenceLine
                y={threshold}
                stroke={THRESH}
                strokeDasharray="4 4"
                strokeWidth={1}
                label={{ value: `threshold ${format(threshold)}`, position: "insideTopRight", fill: "#b4c0d6", fontSize: 11 }}
              />
            )}
            <Area
              type="monotone"
              dataKey="v"
              stroke={SERIES}
              strokeWidth={2}
              fill={`url(#${gid})`}
              connectNulls={false}
              isAnimationActive={false}
              dot={false}
              activeDot={{ r: 4, stroke: "#0f1629", strokeWidth: 2 }}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
