"use client";

import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";

/** Polls `fn` every `intervalMs` while the component is mounted and the tab is visible. */
export function usePoll<T>(fn: () => Promise<T>, intervalMs = 2500, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  useEffect(() => {
    fnRef.current = fn;
  });

  const refresh = useCallback(async () => {
    try {
      const d = await fnRef.current();
      setData(d);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      if (!alive) return;
      if (document.visibilityState === "visible") await refresh();
      if (alive) timer = setTimeout(tick, intervalMs);
    };
    tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intervalMs, refresh, ...deps]);

  return { data, error, loading, refresh };
}

// ---------------------------------------------------------------- shared polling (API-001)
// Components that poll the same endpoint share one request stream, keyed by `key`. Each subscriber keeps its own
// interval; the stream runs at the fastest interval among its current subscribers. Polling pauses while the tab is
// hidden and refreshes immediately when it becomes visible again. The last result stays cached between pages.

interface Snapshot<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

interface Entry<T> {
  snap: Snapshot<T>;
  fetcher: () => Promise<T>;
  subs: Map<string, number>; // subscriber id → interval
  listeners: Set<() => void>;
  timer?: ReturnType<typeof setTimeout>;
  inflight: Promise<void> | null;
  lastAt: number;
}

const entries = new Map<string, Entry<unknown>>();

function entry<T>(key: string, fetcher: () => Promise<T>): Entry<T> {
  let e = entries.get(key) as Entry<T> | undefined;
  if (!e) {
    e = { snap: { data: null, error: null, loading: true }, fetcher, subs: new Map(), listeners: new Set(), inflight: null, lastAt: 0 };
    entries.set(key, e as Entry<unknown>);
  }
  return e;
}

const visible = () => typeof document === "undefined" || document.visibilityState === "visible";
const interval = (e: Entry<unknown>) => Math.min(...e.subs.values());

function schedule(e: Entry<unknown>) {
  clearTimeout(e.timer);
  e.timer = undefined;
  if (!e.subs.size || !visible()) return;
  const wait = Math.max(0, e.lastAt + interval(e) - Date.now());
  e.timer = setTimeout(() => void run(e), wait);
}

function run(e: Entry<unknown>): Promise<void> {
  if (e.inflight) return e.inflight;
  e.inflight = (async () => {
    try {
      const data = await e.fetcher();
      e.snap = { data, error: null, loading: false };
    } catch (err) {
      e.snap = { ...e.snap, error: err instanceof Error ? err.message : String(err), loading: false };
    } finally {
      e.lastAt = Date.now();
      e.inflight = null;
      e.listeners.forEach((l) => l());
      schedule(e);
    }
  })();
  return e.inflight;
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    for (const e of entries.values()) {
      if (!e.subs.size) continue;
      if (!visible()) {
        clearTimeout(e.timer);
        e.timer = undefined;
      } else if (Date.now() - e.lastAt >= interval(e)) void run(e);
      else schedule(e);
    }
  });
}

const EMPTY: Snapshot<never> = { data: null, error: null, loading: true };

/** Like usePoll, but every caller with the same `key` shares a single request per interval. */
export function useSharedPoll<T>(key: string, fn: () => Promise<T>, intervalMs = 2500) {
  const id = useId();
  const fnRef = useRef(fn);
  useEffect(() => {
    fnRef.current = fn;
  });

  const subscribe = useCallback(
    (listener: () => void) => {
      const e = entry<T>(key, () => fnRef.current());
      e.fetcher = () => fnRef.current();
      e.listeners.add(listener);
      e.subs.set(id, intervalMs);
      if (!e.inflight) {
        if (Date.now() - e.lastAt >= intervalMs && visible()) void run(e as Entry<unknown>);
        else schedule(e as Entry<unknown>);
      }
      return () => {
        e.listeners.delete(listener);
        e.subs.delete(id);
        schedule(e as Entry<unknown>);
      };
    },
    [key, id, intervalMs],
  );
  const getSnapshot = useCallback(() => (entries.get(key)?.snap as Snapshot<T> | undefined) ?? EMPTY, [key]);
  const snap = useSyncExternalStore(subscribe, getSnapshot, () => EMPTY as Snapshot<T>);
  const refresh = useCallback(() => run(entry<T>(key, () => fnRef.current()) as Entry<unknown>), [key]);
  return { ...snap, refresh };
}
