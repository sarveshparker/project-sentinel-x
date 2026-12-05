"use client";

import { api } from "@/lib/api";
import type { HistoryPoint } from "@/lib/types";
import { useSharedPoll } from "./usePoll";

// API-001: the metrics history is fetched in full once, then only points newer than the last one we hold
// (`since`). The window is trimmed relative to the newest point (server time), so client clock skew cannot empty it.
const held = new Map<number, { service: string; points: HistoryPoint[] }>();

async function fetchHistory(minutes: number) {
  const have = held.get(minutes);
  const last = have?.points.at(-1)?.ts;
  const res = await api.history(undefined, minutes, last);
  let points = last && have ? [...have.points, ...res.points] : res.points;
  const newest = points.at(-1);
  if (newest) {
    const cutoff = new Date(newest.ts).getTime() - minutes * 60_000;
    points = points.filter((p) => new Date(p.ts).getTime() >= cutoff);
  }
  const out = { service: res.service, points };
  held.set(minutes, out);
  return out;
}

export function useMetricHistory(minutes = 10, intervalMs = 3000) {
  return useSharedPoll(`history:${minutes}`, () => fetchHistory(minutes), intervalMs);
}
