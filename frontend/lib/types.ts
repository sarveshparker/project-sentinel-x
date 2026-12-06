// Mirrors backend/app/schemas.py + serializers in backend/app/incidents/service.py

export type Health = "healthy" | "degraded" | "down" | "unknown";
export type ServiceStatus = "healthy" | "warning" | "degraded" | "down" | "unknown" | "inactive";
export type OverallStatus = "healthy" | "warning" | "degraded" | "critical" | "unknown";
export type Severity = "low" | "medium" | "high" | "critical";
export type IncidentStatus =
  | "open"
  | "investigating"
  | "awaiting_approval"
  | "recovering"
  | "verifying"
  | "recovered"
  | "recovery_failed"
  | "rejected"
  | "auto_resolved";
export type Action =
  | "restart_container"
  | "rollback_config"
  | "rollback_deployment"
  | "monitor_only"
  | "manual_investigation";
export type Scenario = "cpu_hog" | "memory_leak" | "gradual_leak" | "latency_spike" | "error_storm" | "crash" | "bad_config";

export interface Sample {
  service: string;
  cpu_percent?: number | null;
  memory_mb?: number | null;
  memory_percent?: number | null;
  latency_p50_ms?: number | null;
  latency_p95_ms?: number | null;
  error_rate?: number | null;
  request_rate?: number | null;
  availability?: number | null;
  health: Health;
  health_detail?: string[];
  container_status?: string | null;
  restart_count?: number | null;
  uptime_s?: number | null;
  pid?: number | null;
  prometheus?: Record<string, number | null>;
  sources?: Record<string, string>;
  collected_at?: string;
  age_s?: number;
}

export interface Thresholds {
  cpu_percent: number;
  memory_percent: number;
  latency_p95_ms: number;
  error_rate: number;
  consecutive_samples: number;
  zscore: number;
  verify_samples: number;
  verify_timeout_s: number;
}

export interface MetricsSnapshot {
  generated_at: string;
  overall: { status: OverallStatus; reason: string };
  target: { service: string; status: ServiceStatus; reason: string; availability_10m: number | null; sample: Sample | null };
  control_plane: Sample | null;
  agent: { online: boolean; executor: string | null; prometheus: string };
  thresholds: Thresholds;
  incidents: { active: number; recovered: number; auto_resolved: number; total: number; mttr_avg_s: number | null };
}

export interface HistoryPoint {
  ts: string;
  cpu_percent: number | null;
  memory_percent: number | null;
  memory_mb: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  error_rate: number | null;
  request_rate: number | null;
  health: Health | null;
}

export interface ServiceRow {
  name: string;
  kind: string;
  status: ServiceStatus;
  detail: string;
  cpu_percent: number | null;
  memory_mb: number | null;
  memory_percent: number | null;
  latency_p95_ms: number | null;
  error_rate: number | null;
  uptime_s: number | null;
  availability?: number | null;
  last_check: string | null;
  container?: string;
  executor?: string | null;
  container_status?: string | null;
  sources?: Record<string, string>;
}

export interface Signal {
  metric: string;
  kind: "threshold" | "statistical" | "health";
  value: number | string;
  threshold: number | string | null;
  message: string;
}

export interface Evaluation {
  schema_valid: boolean;
  cited: number;
  valid_citations: number;
  invalid_citations: string[];
  grounding_score: number;
  action_allowed: boolean;
  rule_category: string | null;
  rule_agreement: boolean | null;
  original_confidence: number;
  adjusted_confidence: number;
  flags: string[];
  /** evidence ids whose text looks like instructions to the AI (possible prompt injection) */
  injection_suspects?: string[];
  verdict: "trusted" | "needs_review";
}

export interface Diagnosis {
  id: number;
  run: number;
  created_at: string;
  engine: string;
  fallback_reason: string | null;
  latency_ms: number;
  summary: string;
  probable_root_cause: string;
  root_cause_category: string;
  evidence: { evidence_id: string; observation: string }[];
  affected_services: string[];
  severity: Severity;
  confidence: number;
  recommended_action: Action;
  action_rationale: string;
  risk_level: "low" | "medium" | "high";
  verification_criteria: string[];
  alternative_actions: Action[];
  uncertainty_notes: string;
  evaluation: Evaluation;
}

export interface EvidenceItem {
  ref: string;
  kind: string;
  label: string;
  content: string;
  data: Record<string, unknown>;
  captured_at: string;
}

export interface Operation {
  id: number;
  incident_id: number | null;
  action: string;
  target: string;
  params: Record<string, unknown>;
  status: "queued" | "dispatched" | "succeeded" | "failed" | "timed_out";
  requested_by: string;
  queued_at: string;
  dispatched_at: string | null;
  finished_at: string | null;
  output: string | null;
  error: string | null;
  before_metrics: Partial<Sample>;
}

export interface Check {
  name: string;
  expected: string;
  observed: string | null;
  passed: boolean;
}

export interface VerificationRec {
  id: number;
  operation_id: number;
  status: "running" | "passed" | "failed";
  started_at: string;
  finished_at: string | null;
  healthy_streak: number;
  samples_seen: number;
  checks: Check[];
  before: Partial<Sample>;
  after: Partial<Sample>;
  reason: string | null;
}

export interface ApprovalRec {
  id: number;
  action: string;
  decision: "approved" | "rejected";
  operator: string;
  comment: string | null;
  created_at: string;
  expires_at: string | null;
  consumed: boolean;
}

export interface IncidentSummary {
  id: number;
  code: string;
  title: string;
  service: string;
  severity: Severity;
  status: IncidentStatus;
  detected_at: string;
  updated_at: string;
  resolved_at: string | null;
  root_cause: string | null;
  root_cause_category: string | null;
  recovery_status: string;
  recovery_duration_s: number | null;
  attempts: number;
  signals: Signal[];
  recommended_action: Action | null;
  diagnosis_engine: string | null;
  confidence: number | null;
}

export interface IncidentDetail extends IncidentSummary {
  diagnosis: Diagnosis | null;
  diagnoses: Diagnosis[];
  evidence: EvidenceItem[];
  approvals: ApprovalRec[];
  operations: Operation[];
  verifications: VerificationRec[];
}

export interface TimelineEvent {
  id: number;
  incident_id: number | null;
  ts: string;
  kind: string;
  actor: "system" | "ai" | "operator" | "agent";
  message: string;
  data: Record<string, unknown>;
}

export interface StatusInfo {
  backend: { version: string; environment: string; uptime_s: number; database: string };
  ai: {
    provider: string;
    model: string;
    models: string[];
    configured: boolean;
    last_engine: string | null;
    last_ok_at: string | null;
    last_error: string | null;
    calls: number;
    fallbacks: number;
    fallback: string;
  };
  agent: { online: boolean; agent_id: string | null; executor: string | null; prometheus: string; last_seen_s: number | null };
  security: { operator_auth_configured: boolean; agent_auth_configured: boolean };
}

export interface SettingsInfo {
  thresholds: Thresholds;
  monitoring: Record<string, number | string>;
  recovery: {
    allowlist: Record<string, { label: string; risk: string; requires_approval: boolean; description: string }>;
    target_container: string;
    approval_ttl_s: number;
    job_dispatch_timeout_s: number;
    job_execution_timeout_s: number;
  };
  ai: { provider: string; model: string; models: string[]; configured: boolean };
  cors_origins: string[];
}

export interface AuditEntry {
  id: number;
  ts: string;
  actor: string;
  action: string;
  target: string;
  outcome: string;
  detail: string | null;
}

// ---------------------------------------------------------------- impact (FIXORA phase 3)
export type ImpactStatus = "healthy" | "degraded" | "down" | "unknown";

export interface ImpactNode {
  id: string;
  label: string;
  kind: string;
  criticality: "critical" | "high" | "medium" | "low";
  customer_facing: boolean;
  business: string;
  parent: string | null;
  status: ImpactStatus;
  detail: string;
  metrics: Record<string, number | null>;
  impact_score: number;
}

export interface ImpactEdge {
  source: string; // the consumer
  target: string; // the provider it relies on
  kind: "depends_on" | "monitors";
  strength: "hard" | "soft" | "none";
  evidence: string;
}

export interface ImpactRelation {
  id: string;
  depth: number;
  strength: "hard" | "soft";
  via: string;
  label?: string;
  status?: ImpactStatus;
}

export interface BlastRadius {
  node: string;
  affected: ImpactRelation[];
  at_risk: ImpactRelation[];
  customer_facing: boolean;
  business_impact: string[];
  unaffected_healthy: string[];
  score: number;
}

export interface ImpactOrigin extends BlastRadius {
  id: string;
  status: ImpactStatus;
  explained_by: string[];
  rank: number;
  recommendation: string;
}

export interface ImpactGraph {
  generated_at: string;
  nodes: ImpactNode[];
  edges: ImpactEdge[];
  analysis: {
    origins: ImpactOrigin[];
    symptoms: { id: string; status: ImpactStatus; explained_by: string[] }[];
    unknown: string[];
    summary: string;
  };
  weights: Record<string, number>;
}

export interface ImpactNodeDetail {
  node: ImpactNode;
  upstream: ImpactRelation[];
  downstream: ImpactRelation[];
  blast_radius: BlastRadius;
  edges: ImpactEdge[];
}

// ---------------------------------------------------------------- copilot (FIXORA phase 4)
export interface CopilotCitation {
  ref: string; // C1, C2 … as cited in the answer text
  kind: string;
  label: string;
  link: string; // dashboard page that shows the same data
  cited: boolean;
}

export interface CopilotMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  engine: string | null; // "claude:<model>" or "deterministic"
  fallback_reason: string | null;
  citations: CopilotCitation[];
  tools: { name: string; args: Record<string, unknown>; ok: boolean; error?: string }[];
  guardrails: {
    citations_valid?: string[];
    citations_removed?: string[];
    uncited?: boolean;
    action_claim_flagged?: boolean;
    evidence_items?: number;
  };
  latency_ms: number;
  created_at: string;
}

export interface CopilotStatus {
  llm_configured: boolean;
  provider: string;
  model: string;
  daily_budget: { used: number; limit: number };
  read_only: boolean;
  suggestions: string[];
}

// ---------------------------------------------------------------- deployments (FIXORA phase 5)
export type DeployCheckStatus =
  | "waiting"
  | "clean"
  | "regressed"
  | "inconclusive"
  | "not_deployed"
  | "verifying"
  | "verified"
  | "verification_failed";

export interface DeployWindowStats {
  samples: number;
  error_rate: number | null;
  latency_p95_ms: number | null;
  availability: number | null;
}

export interface DeployRule {
  metric: "error_rate" | "latency_p95_ms" | "availability";
  rule: string;
  before?: number;
  after?: number;
  regressed?: boolean;
}

export interface Deployment {
  id: number;
  service: string;
  kind: "deploy" | "rollback";
  version: string;
  previous_version: string | null;
  requested_by: string;
  note: string | null;
  created_at: string;
  deployed_at: string | null;
  operation: { id: number; action: string; status: Operation["status"]; output: string | null; error: string | null };
  check_status: DeployCheckStatus;
  comparison: {
    before: DeployWindowStats;
    after: DeployWindowStats;
    rules: DeployRule[];
    checked_at: string;
    windows: { before: string; after: string };
  } | null;
  incident: { id: number; code: string; status: string } | null;
}

export interface DeploymentsOverview {
  service: string;
  running_version: string | null;
  deployable: string[];
  last_known_good: { version: string; deployment_id: number; evidence: "clean" | "verified" } | null;
  rollback_target: string | null;
  rollback_unavailable_reason: string | null;
  in_flight: { id: number; action: string; status: string } | null;
  active_incident: { id: number; code: string; status: string } | null;
  agent_online: boolean;
  check: { before_window_s: number; settle_s: number; after_window_s: number; min_samples: number; rules: DeployRule[] };
  deployments: Deployment[];
}

// ---------------------------------------------------------------- priority (FIXORA phase 6)
export type PriorityClass = "P1" | "P2" | "P3" | "P4";

export interface PriorityFactor {
  key: "severity" | "affected" | "criticality" | "customer" | "urgency" | "complexity";
  label: string;
  points: number;
  max: number;
  reason: string;
}

export interface PriorityRow {
  rank: number;
  incident: { id: number; code: string; title: string; service: string; severity: string; status: string; detected_at: string };
  score: number;
  class: PriorityClass;
  class_label: string;
  factors: PriorityFactor[];
  reasons: string[];
  affected_services: string[];
  facts: { affected_source: string; minutes_open: number; recommended_action: string | null; [k: string]: unknown };
  recommended_response: string;
  investigation_order: {
    steps: { id: string; label: string; status: string; role: "likely origin" | "symptom"; why: string }[];
    note: string;
  };
}

export interface PriorityQueue {
  computed_at: string;
  model: string;
  scope: "active" | "all";
  weights: { key: PriorityFactor["key"]; label: string; max: number; rule: string }[];
  classes: { class: PriorityClass; min_score: number; label: string }[];
  incidents: PriorityRow[];
}

// ---------------------------------------------------------------- replay (FIXORA phase 7)
export type ReplayStageKey =
  | "normal"
  | "metric_change"
  | "detection"
  | "created"
  | "investigation"
  | "root_cause"
  | "recommendation"
  | "approval"
  | "execution"
  | "verification"
  | "final";
export type ReplayStageState = "recorded" | "not_reached" | "not_applicable" | "unavailable";

export interface ReplayStage {
  key: ReplayStageKey;
  label: string;
  state: ReplayStageState;
  at: string | null;
  summary: string;
  lead_s?: number | null;
  action?: string | null;
  baseline?: Record<string, number | string | null> | null;
  diagnoses?: { id: number; run: number; at: string; engine: string; category: string | null; root_cause: string | null; action: string | null; verdict: string | null }[];
  approvals?: { id: number; at: string; decision: string; action: string; operator: string; comment: string | null }[];
  operations?: { id: number; action: string; status: string; queued_at: string | null; dispatched_at: string | null; finished_at: string | null; error: string | null }[];
  verifications?: { id: number; status: string; started_at: string | null; finished_at: string | null; reason: string | null; checks: { name: string; passed: boolean; detail?: string }[] | null }[];
}

export type ReplayPoint = HistoryPoint & { availability: number | null; version: string | null; samples: number };

export interface ReplayEvent extends TimelineEvent {
  stage: ReplayStageKey | null;
  source: "incident" | "demo control" | "deployment";
}

export interface Replay {
  incident: { id: number; code: string; title: string; service: string; severity: string; status: IncidentStatus; detected_at: string; resolved_at: string | null; root_cause_category: string | null };
  generated_at: string;
  stages: ReplayStage[];
  durations: {
    first_breach_to_detection_s: number | null;
    detection_to_diagnosis_s: number | null;
    diagnosis_to_approval_s: number | null;
    approval_to_execution_s: number | null;
    execution_to_verified_s: number | null;
    total_s: number | null;
  };
  metrics: { window_start: string; window_end: string; bucket_s: number; source: string; points: ReplayPoint[] };
  thresholds: { cpu_percent: number; memory_percent: number; latency_p95_ms: number; error_rate: number };
  before_after: {
    verification_id: number;
    status: string;
    note: string;
    rows: { metric: string; label: string; before: number | string | null; after: number | string | null; before_text: string; after_text: string }[];
  } | null;
  relationships: {
    demo_controls: (TimelineEvent & { before_detection_s: number | null })[];
    deployments: { id: number; kind: string; from: string | null; to: string; check_status: string | null }[];
    previous_incident: { id: number; code: string; title: string; status: string; gap_s: number | null } | null;
    next_incident: { id: number; code: string; title: string; status: string } | null;
  };
  events: ReplayEvent[];
}

// ---------------------------------------------------------------- predict (FIXORA phase 8)
export type TrendState = "insufficient_data" | "above_threshold" | "rising" | "mixed" | "falling" | "stable";
export type RiskLevel = "high" | "elevated" | "low" | "minimal";

export interface TrendEta {
  minutes: number;
  low_minutes: number;
  high_minutes: number | null;
  at: string;
  threshold_text: string;
}

export interface TrendMetric {
  metric: "cpu_percent" | "memory_percent" | "latency_p95_ms" | "error_rate";
  label: string;
  unit: string;
  threshold: number;
  threshold_text: string;
  points: { ts: string; avg: number; max: number; samples: number }[];
  last: number | null;
  last_text: string;
  /** Latest restart in the window (uptime went down): only data after it is fitted. */
  restart_at: string | null;
  fit: { n: number; slope_per_min: number; r2: number; t: number | null; change: number; span_min: number; slope_text: string } | null;
  state: TrendState;
  eta: TrendEta | null;
  eta_note: string;
  line: { ts: string; value: number }[];
  projection: { ts: string; value: number }[];
  summary: string;
}

export interface ServiceRisk {
  service: string;
  source: "samples" | "rollups";
  samples: number;
  restart_at: string | null;
  metrics: TrendMetric[];
  risk: { score: number; level: RiskLevel; level_label: string; factors: { key: string; label: string; max: number; points: number; reason: string }[] };
  recurrence: {
    days: number;
    count: number;
    categories: Record<string, number>;
    repeated: { category: string; count: number }[];
    median_gap_hours: number | null;
    incidents: { id: number; code: string; title: string; status: string; category: string | null; detected_at: string }[];
  };
  active_incident: { id: number; code: string; status: string } | null;
}

export interface Predictions {
  computed_at: string;
  window_min: number;
  windows: number[];
  method: { model: string; fit: string; significance: string; time_to_threshold: string; caveats: string[]; disclaimer: string };
  risk_factors: { key: string; label: string; max: number; rule: string }[];
  levels: { level: RiskLevel; label: string; min_score: number }[];
  confirmed_incidents: { id: number; code: string; title: string; service: string; severity: string; status: string; detected_at: string }[];
  anomalies: { service: string; metric: string; ts: string; value: number | string; threshold: number | string; message: string; incident: { id: number; code: string } | null }[];
  predicted_risks: { service: string; metric: string; label: string; eta: TrendEta | null; summary: string }[];
  services: ServiceRisk[];
  early_warnings: TimelineEvent[];
}

// ---------------------------------------------------------------- knowledge (FIXORA phase 9)
export interface KnowledgeAttempt {
  operation_id: number;
  action: string;
  action_label: string;
  status: string;
  executed: boolean;
  verification: "passed" | "failed" | "running" | null;
  reason: string | null;
  at: string | null;
  version: string | null;
}

export interface KnowledgeRecord {
  id: number;
  code: string;
  title: string;
  service: string;
  severity: string;
  status: string;
  detected_at: string;
  resolved_at: string | null;
  duration_s: number | null;
  category: string | null;
  category_label: string;
  root_cause: string | null;
  summary: string | null;
  diagnosis: { engine: string; recommended_action: string | null; confidence: number | null } | null;
  signals: string[];
  signal_labels: string[];
  signal_messages: string[];
  attempts: KnowledgeAttempt[];
  outcome: "verified_recovery" | "auto_resolved" | "active" | string;
  outcome_label: string;
  verified_action: string | null;
}

export interface SimilarityFactor { label: string; max: number; points: number; reason: string }
export type SimilarityLevel = "strong" | "partial" | "weak";
export interface SimilarRecord extends KnowledgeRecord {
  similarity: { score: number; level: SimilarityLevel; factors: SimilarityFactor[] };
  earlier: boolean;
}

export type SuggestionState = "eligible" | "caution" | "blocked" | "manual" | "not_needed";
export interface SuggestionCheck { name: string; result: "pass" | "fail" | "warn" | "info"; detail: string }
export interface SuggestionEvidence {
  incident_id: number;
  code: string;
  similarity: number;
  category: string | null;
  version: string | null;
  reason: string | null;
  at: string | null;
}
export interface Suggestion {
  action: string;
  label: string;
  executable: boolean;
  state: SuggestionState;
  state_label: string;
  checks: SuggestionCheck[];
  verified: SuggestionEvidence[];
  failed: SuggestionEvidence[];
  evidence: string;
  runbook: { category: string; when: string; why: string } | null;
  support: number;
}

export interface Runbook {
  category: string;
  version: string;
  title: string;
  symptoms: string[];
  checks: string[];
  actions: { action: string; when: string; why: string }[];
  verification: string[];
  cautions: string[];
}

export interface KnowledgeMethod {
  search: string;
  similarity: { label: string; max: number; rule: string }[];
  levels: Record<SimilarityLevel, number>;
  success: string;
  validation: string[];
  caveat: string;
}

export interface KnowledgeSimilar {
  computed_at: string;
  incident: KnowledgeRecord;
  similar: SimilarRecord[];
  suggestions: Suggestion[];
  runbook: Runbook | null;
  searched: number;
  method: KnowledgeMethod;
}

export interface KnowledgeSearch {
  query: string;
  terms: string[];
  incident_codes: number[];
  incidents: (KnowledgeRecord & { score: number; matched: string[] })[];
  incident_total: number;
  runbooks: { category: string; title: string; version: string; symptoms: string[]; score: number; matched: string[] }[];
  searched: number;
  method: string;
}

export interface FailurePattern {
  category: string;
  label: string;
  count: number;
  last_7_days: number;
  repeated: boolean;
  last_seen: string;
  last_code: string;
  last_id: number;
  services: string[];
  signal_patterns: { signals: string[]; count: number }[];
  outcomes: Record<string, number>;
  actions: { action: string; label: string; verified: number; failed: number }[];
  median_recovery_s: number | null;
  has_runbook: boolean;
}

export interface KnowledgeOverview {
  computed_at: string;
  totals: {
    incidents: number;
    verified_recoveries: number;
    auto_resolved: number;
    active: number;
    actions_run: number;
    verification_passed: number;
    verification_failed: number;
  };
  patterns: FailurePattern[];
  runbooks: { category: string; title: string; symptoms: string[]; actions: string[] }[];
  runbook_version: string;
  searched: number;
  not_searched: number;
  method: KnowledgeMethod;
}

// ---------------------------------------------------------------- optimisation (phase 10)
export interface Money {
  amount: number;
  currency: string;
  per: string;
}

export type FindingKind =
  | "overprovisioned_memory"
  | "excessive_usage"
  | "repeated_cpu_spikes"
  | "memory_released_by_restart"
  | "idle_demo_service";

export interface EstimatedSavings {
  memory_mb?: number;
  memory_mb_hours?: number;
  cpu_core_minutes?: number;
  money: Money | null;
  counts_toward_total: boolean;
  basis: string;
}

export interface OptimizationFinding {
  kind: FindingKind;
  service: string;
  impact: "saving" | "risk" | "efficiency";
  title: string;
  evidence: string[];
  recommendation: string;
  estimated_savings: EstimatedSavings | null;
  risks: string[];
  links: { label: string; href: string }[];
}

export interface OptimizationCheck {
  service: string;
  kind: FindingKind | "all";
  outcome: "not_enough_data" | "unknown" | "no_finding";
  detail: string;
}

export interface ServiceUsage {
  service: string;
  minutes: number;
  coverage: number;
  span_hours: number;
  first: string | null;
  last: string | null;
  cpu: { avg: number; p95: number; max: number } | null;
  memory_mb: { avg: number; p95: number; max: number } | null;
  allocation: { memory_mb: number | null; source: string };
  cpu_allocation: { cores: number | null; note: string };
  memory_share_of_allocation: number | null;
}

export interface VerifiedSaving {
  service: string;
  from_mb: number;
  to_mb: number;
  saved_mb: number;
  at: string;
  minutes_measured: number;
  peak_memory_percent: number | null;
  memory_incidents: string[];
  status: "verified" | "measuring" | "not_verified";
  money: Money | null;
}

export interface Optimization {
  computed_at: string;
  window_min: number;
  windows: Record<string, string>;
  services: ServiceUsage[];
  findings: OptimizationFinding[];
  checks: OptimizationCheck[];
  estimated: { memory_mb: number; money: Money | null; note: string };
  verified: { items: VerifiedSaving[]; memory_mb: number; money: Money | null; note: string };
  pricing: { configured: boolean; price_gb_month: number | null; currency: string; note: string };
  thresholds: { cpu_percent: number; memory_percent: number };
  method: {
    rules: { kind: FindingKind; label: string; rule: string }[];
    estimated: string;
    verified: string;
    disclaimer: string;
  };
}
