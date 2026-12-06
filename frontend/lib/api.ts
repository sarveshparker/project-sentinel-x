// Centralized API client. Every backend call goes through here.
import type {
  Action,
  AuditEntry,
  CopilotMessage,
  CopilotStatus,
  Deployment,
  DeploymentsOverview,
  HistoryPoint,
  ImpactGraph,
  ImpactNodeDetail,
  IncidentDetail,
  IncidentSummary,
  KnowledgeOverview,
  KnowledgeSearch,
  KnowledgeSimilar,
  MetricsSnapshot,
  Operation,
  Optimization,
  Predictions,
  PriorityQueue,
  Replay,
  Runbook,
  Scenario,
  ServiceRow,
  SettingsInfo,
  StatusInfo,
  Thresholds,
  TimelineEvent,
} from "./types";
import { getOperator, setOperator } from "./operator";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit & { operator?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (init.operator) {
    const op = getOperator();
    if (!op) throw new ApiError(401, "Operator sign-in required");
    headers["x-operator-key"] = op.key;
  }
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers, cache: "no-store" });
  } catch {
    throw new ApiError(0, `Cannot reach the CODE HIRA backend at ${API_URL}`);
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (init.operator && res.status === 401) {
      // The server no longer accepts the stored key (rotated or revoked): drop the stale session.
      setOperator(null);
      throw new ApiError(401, "Your operator key was rejected by the server. Sign in again.");
    }
    throw new ApiError(res.status, errorDetail(body?.detail) || res.statusText || `HTTP ${res.status}`);
  }
  return body as T;
}

/** FastAPI returns a string, or a list of validation errors: turn either into one readable sentence. */
function errorDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d: { loc?: (string | number)[]; msg?: string }) => {
        const field = (d.loc ?? []).filter((x) => x !== "body").join(".");
        return field ? `${field}: ${d.msg}` : String(d.msg ?? "invalid input");
      })
      .join("; ");
  return detail == null ? "" : JSON.stringify(detail);
}

export type VerifyResult = "ok" | "rejected" | "disabled" | "limited" | "unreachable" | "error";

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined, operator: true });

export const api = {
  // public, read-only
  health: () => request<{ status: string; version: string; environment: string; agent_online: boolean }>("/health"),
  status: () => request<StatusInfo>("/api/status"),
  metrics: () => request<MetricsSnapshot>("/api/metrics"),
  history: (service?: string, minutes = 10, since?: string) =>
    request<{ service: string; points: HistoryPoint[] }>(
      `/api/metrics/history?minutes=${minutes}${service ? `&service=${encodeURIComponent(service)}` : ""}${
        since ? `&since=${encodeURIComponent(since)}` : ""
      }`,
    ),
  services: () => request<{ services: ServiceRow[] }>("/api/services"),
  logs: (limit = 100) => request<{ service: string; lines: { ts: string; line: string }[] }>(`/api/logs?limit=${limit}`),
  incidents: (status: "all" | "active" | "resolved" = "all", limit = 50) =>
    request<{ incidents: IncidentSummary[] }>(`/api/incidents?status=${status}&limit=${limit}`),
  incident: (id: number) => request<IncidentDetail>(`/api/incidents/${id}`),
  timeline: (id: number) => request<{ events: TimelineEvent[] }>(`/api/incidents/${id}/timeline`),
  events: (limit = 30) => request<{ events: TimelineEvent[] }>(`/api/events?limit=${limit}`),
  operations: (limit = 50) => request<{ operations: Operation[] }>(`/api/recovery/operations?limit=${limit}`),
  settings: () => request<SettingsInfo>("/api/settings"),
  impact: () => request<ImpactGraph>("/api/impact"),
  impactNode: (id: string) => request<ImpactNodeDetail>(`/api/impact/${encodeURIComponent(id)}`),
  priority: (scope: "active" | "all" = "active", limit = 20) =>
    request<PriorityQueue>(`/api/priority?scope=${scope}&limit=${limit}`),
  predictions: (window = 15) => request<Predictions>(`/api/predictions?window=${window}`),
  replay: (id: number) => request<Replay>(`/api/incidents/${id}/replay`),
  knowledge: () => request<KnowledgeOverview>("/api/knowledge"),
  knowledgeSearch: (q: string, limit = 20) =>
    request<KnowledgeSearch>(`/api/knowledge/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  knowledgeSimilar: (id: number) => request<KnowledgeSimilar>(`/api/knowledge/similar/${id}`),
  runbooks: () => request<{ version: string; runbooks: Runbook[] }>("/api/knowledge/runbooks"),
  optimize: (window = 1440) => request<Optimization>(`/api/optimize?window=${window}`),
  deployments: (limit = 20) => request<DeploymentsOverview>(`/api/deployments?limit=${limit}`),
  copilotStatus: () => request<CopilotStatus>("/api/copilot/status"),
  copilotConversation: (id: string) =>
    request<{ id: string; messages: CopilotMessage[] }>(`/api/copilot/conversations/${encodeURIComponent(id)}`),
  // Read-only, so no operator key: anyone viewing the dashboard can ask (rate-limited on the server).
  copilotAsk: (question: string, conversationId?: string | null) =>
    request<{ conversation_id: string; message: CopilotMessage }>("/api/copilot/ask", {
      method: "POST",
      body: JSON.stringify({ question, ...(conversationId ? { conversation_id: conversationId } : {}) }),
    }),

  // operator-only (server verifies the key on every call)
  replayAudit: (id: number) => request<{ entries: AuditEntry[] }>(`/api/incidents/${id}/replay/audit`, { operator: true }),
  audit: (limit = 50) => request<{ entries: AuditEntry[] }>(`/api/audit?limit=${limit}`, { operator: true }),
  verifyOperator: (key: string): Promise<VerifyResult> =>
    fetch(`${API_URL}/api/auth/verify`, { method: "POST", headers: { "x-operator-key": key } }).then(
      (r) =>
        r.ok ? "ok" : r.status === 401 ? "rejected" : r.status === 503 ? "disabled" : r.status === 429 ? "limited" : "error",
      () => "unreachable",
    ),
  injectFailure: (scenario: Scenario) =>
    post<{ operation_id: number; agent_online: boolean }>("/api/demo/inject-failure", { scenario }),
  deploy: (version: string, note?: string) =>
    post<{ deployment: Deployment; agent_online: boolean }>("/api/deployments", { version, note }),
  investigate: (id: number) => post<{ status: string }>(`/api/incidents/${id}/investigate`),
  approve: (id: number, action: Action | string, operator: string, comment?: string) =>
    post<{ approval_id: number }>(`/api/incidents/${id}/approve`, { action, operator, comment }),
  reject: (id: number, operator: string, reason: string) =>
    post<{ approval_id: number }>(`/api/incidents/${id}/reject`, { operator, reason }),
  recover: (id: number, approvalId?: number) =>
    post<{ operation: Operation; agent_online: boolean }>(`/api/incidents/${id}/recover`, { approval_id: approvalId }),
  updateThresholds: (t: Partial<Thresholds>) =>
    request<{ thresholds: Thresholds }>("/api/settings/thresholds", {
      method: "PUT",
      body: JSON.stringify(t),
      operator: true,
    }),
};
