/**
 * API client — talks to the cloud backend (FastAPI in cloud-backend/).
 *
 * The base URL is read from VITE_CLOUD_BACKEND_URL (set in .env). For local dev
 * this is http://localhost:8000. For customer deployments, it's their own
 * server URL. The Vite dev server also proxies /api/* to the backend, so
 * relative paths work too.
 *
 * Every function here maps 1:1 to an endpoint in cloud-backend/app/api/.
 */

const BASE_URL =
  (import.meta as any).env?.VITE_CLOUD_BACKEND_URL || "/api";

// Strip a trailing "/api" if someone accidentally included it in the env var
const API_BASE = BASE_URL.endsWith("/api")
  ? BASE_URL.slice(0, -4)
  : BASE_URL;

const KEY_STORAGE = "doppel_api_key";

/** The org API key is kept in sessionStorage (cleared when the tab closes), never in the bundle. */
export function getApiKey(): string {
  try { return sessionStorage.getItem(KEY_STORAGE) || ""; } catch { return ""; }
}
export function setApiKey(key: string): void {
  try {
    if (key) sessionStorage.setItem(KEY_STORAGE, key.trim());
    else sessionStorage.removeItem(KEY_STORAGE);
  } catch { /* storage unavailable */ }
}

export class AuthError extends Error {
  constructor(message: string) { super(message); this.name = "AuthError"; }
}

async function request<T>(
  path: string,
  init?: RequestInit
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(getApiKey() ? { "X-API-Key": getApiKey() } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body.detail) detail = body.detail;
    } catch {
      /* ignore */
    }
    if (res.status === 401) {
      throw new AuthError(getApiKey() ? "API key rejected — check Settings." : "Enter your API key in Settings.");
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

// ===== Types =====

export type PolicyAction = "faker" | "redact" | "keep" | "block";

export interface Policy {
  id: number;
  org_id: number;
  entity_type: string;
  action: PolicyAction;
  is_default: boolean;
  version: number;
}

export interface PolicyCreate {
  org_id?: number;
  entity_type: string;
  action: PolicyAction;
}

export interface PolicyUpdate {
  action?: PolicyAction;
  entity_type?: string;
}

export interface AuditEvent {
  id: number;
  event_type: "mask" | "detect" | "file" | "fail_closed" | "demask";
  entity_types: Record<string, number> | null;
  entity_count: number;
  latency_ms: number | null;
  timestamp: string;
}

export interface AuditStats {
  time_window_hours: number;
  total_events: number;
  by_event_type: Record<string, number>;
  fail_closed_events: number;
  avg_latency_ms: number | null;
  total_entities_masked: number;
  entity_type_breakdown: Record<string, number>;
}

export interface TimeseriesPoint {
  t: string;                       // UTC bucket start, "...Z"
  events: number;
  entities: number;
  by_event_type: Record<string, number>;
}
export interface Timeseries {
  bucket: "hour" | "day";
  hours: number;
  points: TimeseriesPoint[];
}

export interface PolicyChange {
  id: number;
  entity_type: string;
  old_action: string | null;
  new_action: string | null;
  changed_at: string;
}

export interface EndpointInfo {
  id: number;
  hostname: string | null;
  version: string | null;
  last_seen: string | null;
  is_active: boolean;
  created_at: string;
}

export interface AdminAction {
  id: number;
  action: string;
  target: string | null;
  timestamp: string;
}

export type ImagePolicy = "default" | "block" | "warn";
export interface TenantConfig {
  deny_terms: string[];
  tenant_domains: string[];
  custom_labels: Record<string, string>;
  image_policy: ImagePolicy;
  version: number;
}

/** GET /health — service name and version, used as the connectivity probe. */
export interface HealthStatus {
  status: string;
  service: string;
  version: string;
}

export interface CopilotProviderStatus {
  provider: string;
  model: string;
  available: boolean;
  disabled: boolean;
  cooldown_s: number;
  last_error: string | null;
}

export interface CopilotStatus {
  feature: string;
  enabled: boolean;
  available: boolean;
  implemented: boolean;
  reason: string | null;
  tools: string[];
  providers: CopilotProviderStatus[];
}

export interface CopilotChange {
  entity_type: string;
  current_action: string | null;
  proposed_action: string;
}

export interface CopilotSimulation {
  cases: number;
  changed: number;
  blocked: number;
  newly_redacted: number;
  newly_faked: number;
  newly_kept: number;
  newly_blocked: number;
  warnings: string[];
  labels: { label: string; before: string; after: string; spans: number; cases: number }[];
}

export interface CopilotProposal {
  id: number;
  org_id: number;
  entity_type: string;
  current_action: string | null;
  proposed_action: string;
  changes: CopilotChange[];
  simulation: CopilotSimulation | null;
  deny_terms: { operation: "add" | "remove"; terms: string[] } | null;
  internal_domains: { operation: "add" | "remove"; domains: string[] } | null;
  semantic_label: { operation: "add" | "remove"; label: string; description: string; action: string | null } | null;
  provider: string | null;
  status: "proposed" | "applied" | "rejected" | "expired";
  created_at: string;
  decided_at: string | null;
}

export interface CopilotChatResponse {
  reply: string;
  provider: string;
  model: string;
  proposal: CopilotProposal | null;
}

export interface AskAuditResponse {
  answer: string;
  sql: string;
  rows: Record<string, unknown>[];
  provider: string;
  model: string;
}

export interface WeeklySummary {
  id: number;
  org_id: number;
  week_start: string;
  metrics: {
    total_events?: number;
    total_entities?: number;
    fail_closed_events?: number;
    anomaly_count?: number;
    avg_latency_ms?: number | null;
    top_entity_types?: Record<string, number>;
  };
  narrative: string | null;
  created_at: string;
}

export interface AnomalyItem {
  id: number;
  org_id: number;
  window_start: string;
  window_end: string;
  score: number;
  reason_code: string;
  created_at: string;
}

// ===== Endpoints =====

export const api = {
  /** Health check — used by the Topbar and Settings to confirm the backend is reachable. */
  health: () => request<HealthStatus>("/health"),

  // ----- Policies -----

  /** List all policies for the org (default org_id=1). */
  listPolicies: (orgId = 1) =>
    request<Policy[]>(`/api/policies?org_id=${orgId}`),

  /** Create a new policy. */
  createPolicy: (body: PolicyCreate) =>
    request<Policy>("/api/policies", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  /** Update an existing policy (action or entity_type). */
  updatePolicy: (id: number, body: PolicyUpdate) =>
    request<Policy>(`/api/policies/${id}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  /** Delete a policy. */
  deletePolicy: (id: number) =>
    request<void>(`/api/policies/${id}`, { method: "DELETE" }),

  /** Export all policies as JSON (Settings shows the snapshot the local backend pulls). */
  exportPolicies: (orgId = 1) =>
    request<Record<string, string>>(`/api/policies/export?org_id=${orgId}`),

  // ----- Audit -----

  /** List audit events (optionally filtered by event_type). */
  listAudit: (params?: { orgId?: number; eventType?: string; limit?: number }) => {
    const q = new URLSearchParams();
    if (params?.orgId) q.set("org_id", String(params.orgId));
    if (params?.eventType) q.set("event_type", params.eventType);
    if (params?.limit) q.set("limit", String(params.limit));
    return request<AuditEvent[]>(`/api/audit?${q.toString()}`);
  },

  /** Aggregated stats for the dashboard overview. */
  auditStats: (hours = 24, orgId = 1) =>
    request<AuditStats>(`/api/audit/stats?hours=${hours}&org_id=${orgId}`),

  /** Event counts per hour/day bucket (zero-filled), for the activity chart. */
  auditTimeseries: (hours = 24, bucket: "hour" | "day" = "hour") =>
    request<Timeseries>(`/api/audit/timeseries?hours=${hours}&bucket=${bucket}`),

  // ----- Policy history -----
  policyHistory: (limit = 50) => request<PolicyChange[]>(`/api/policies/history?limit=${limit}`),

  // ----- Devices -----
  listEndpoints: () => request<EndpointInfo[]>("/api/endpoints"),
  deactivateEndpoint: (id: number) => request<void>(`/api/endpoints/${id}`, { method: "DELETE" }),

  // ----- Admin -----
  adminLog: (limit = 50) => request<AdminAction[]>(`/api/admin/log?limit=${limit}`),
  /** Issue a new enrollment key. It is shown once; existing devices keep working. */
  rotateEnrollKey: () => request<{ enroll_key: string }>("/api/admin/rotate-enroll-key", { method: "POST" }),

  // ----- Detection settings (deny terms, internal domains, image policy) -----
  getTenantConfig: () => request<TenantConfig>("/api/tenant-config"),
  putTenantConfig: (body: Omit<TenantConfig, "version">) =>
    request<TenantConfig>("/api/tenant-config", { method: "PUT", body: JSON.stringify(body) }),

  /** Delete an audit event (GDPR right to erasure). */
  deleteAudit: (id: number) =>
    request<void>(`/api/audit/${id}`, { method: "DELETE" }),

  // ----- Policy Copilot (F4, only mounted when CLOUD_COPILOT_ENABLED=1) -----
  copilotStatus: () => request<CopilotStatus>("/api/copilot/status"),
  copilotChat: (message: string) =>
    request<CopilotChatResponse>("/api/copilot/chat", {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
  copilotProposals: (limit = 20) =>
    request<CopilotProposal[]>(`/api/copilot/proposals?limit=${limit}`),
  approveProposal: (id: number) =>
    request<CopilotProposal>(`/api/copilot/proposals/${id}/approve`, { method: "POST" }),
  rejectProposal: (id: number) =>
    request<CopilotProposal>(`/api/copilot/proposals/${id}/reject`, { method: "POST" }),

  // ----- Audit Insights (F5, only mounted when CLOUD_INSIGHTS_ENABLED=1) -----
  insightsStatus: () => request<CopilotStatus>("/api/insights/status"),
  askAuditLog: (question: string) =>
    request<AskAuditResponse>("/api/insights/ask", {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  listWeeklySummaries: (limit = 12) =>
    request<WeeklySummary[]>(`/api/insights/weekly?limit=${limit}`),
  summarizeWeek: (week_start: string) =>
    request<WeeklySummary>("/api/insights/summarize", {
      method: "POST",
      body: JSON.stringify({ week_start }),
    }),
  listAnomalies: (limit = 25) =>
    request<AnomalyItem[]>(`/api/insights/anomalies?limit=${limit}`),
  scanAnomalies: (hours = 1, method = "ensemble") =>
    request<AnomalyItem[]>("/api/insights/anomalies/scan", {
      method: "POST",
      body: JSON.stringify({ hours, method }),
    }),
};
