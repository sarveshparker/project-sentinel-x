// Operator session. The key is held only in memory for this page and is sent as a header; the BACKEND decides
// whether it is valid on every request. It is never written to storage (SEC-004), so a reload or closing the tab
// signs out. Only the operator's name (not secret) is remembered in sessionStorage to pre-fill the sign-in form.
export interface OperatorSession {
  name: string;
  key: string;
}

const NAME_STORAGE = "sentinel.operator.name";
const LEGACY_STORAGE = "sentinel.operator"; // older builds stored {name, key} here
const listeners = new Set<() => void>();
let current: OperatorSession | null = null;

if (typeof window !== "undefined") {
  try {
    sessionStorage.removeItem(LEGACY_STORAGE);
  } catch {
    /* storage unavailable */
  }
}

export function getOperator(): OperatorSession | null {
  return current;
}

/** The last operator name used in this tab (never the key). */
export function getRememberedName(): string {
  if (typeof window === "undefined") return "";
  try {
    return sessionStorage.getItem(NAME_STORAGE) ?? "";
  } catch {
    return "";
  }
}

export function setOperator(s: OperatorSession | null) {
  current = s;
  try {
    if (s) sessionStorage.setItem(NAME_STORAGE, s.name);
  } catch {
    /* storage unavailable: the name just won't be pre-filled */
  }
  listeners.forEach((l) => l());
}

export function subscribeOperator(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}
