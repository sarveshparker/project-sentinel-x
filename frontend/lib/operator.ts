// Operator session. The key lives only in this tab's sessionStorage and is sent as a header;
// the BACKEND decides whether it is valid on every request. Closing the tab signs out.
export interface OperatorSession {
  name: string;
  key: string;
}

const STORAGE = "sentinel.operator";
const listeners = new Set<() => void>();
let cached: OperatorSession | null | undefined;

export function getOperator(): OperatorSession | null {
  if (typeof window === "undefined") return null;
  if (cached === undefined) {
    try {
      cached = JSON.parse(sessionStorage.getItem(STORAGE) || "null");
    } catch {
      cached = null;
    }
  }
  return cached ?? null;
}

export function setOperator(s: OperatorSession | null) {
  cached = s;
  if (s) sessionStorage.setItem(STORAGE, JSON.stringify(s));
  else sessionStorage.removeItem(STORAGE);
  listeners.forEach((l) => l());
}

export function subscribeOperator(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}
