export type SourceType = "form" | "image" | "pdf" | "audio" | "contract";

export type ConsistencyStatus = "consistent" | "ambiguous" | "inconsistent";

export type PerturbationType =
  | "deleted_attachment"
  | "modified_date_contradiction"
  | "corrupted_attachment";

export interface EvidenceItem {
  evidence_id: string;
  source_type: SourceType;
  source_ref?: string;
  claim: string;
  confidence: number;
  attributes?: Record<string, unknown>;
}

export interface EvidenceStore {
  claim_id: string;
  domain: "auto";
  evidences: EvidenceItem[];
  fraud: {
    score: number;
    signals: string[];
  };
  consistency: {
    status: ConsistencyStatus;
    issues: string[];
  };
}

export interface LetterDraft {
  claim_id: string;
  subject: string;
  body: string;
  tone: "approval" | "decline" | "request_documents" | "under_review";
  citations: string[];
}

export interface DecisionOutput {
  claim_id: string;
  decision: "covered" | "not_covered" | "undetermined";
  route: "automatic" | "human_review" | "fraud_review";
  fraud_risk: "low" | "medium" | "high" | "unknown";
  fraud_score: number;
  fraud_signals: string[];
  eligible_amount_eur: number | null;
  citations: string[];
  confidence: number;
  needs_human_review: boolean;
  explanation: string;
  error_codes: string[];
  regeneration_count: number;
  letter_draft?: LetterDraft | null;
}

export interface ClaimCatalogItem {
  claim_id: string;
  policy_id: string;
  domain: string;
  incident_date: string;
  incident_type: string;
  incident_description: string;
  estimated_amount_eur: number;
  deductible_eur: number;
  attachments: Array<{ path: string; type: string; exists: boolean }>;
  status: string;
  updated_at: string | null;
}

export interface AgentTelemetryItem {
  agent_name: string;
  status: string;
  latency_ms: number;
  error_code: string | null;
  estimated_cost_usd: number;
  metadata: Record<string, unknown>;
}

export interface EvaluationStepResponse {
  claim_id: string;
  status: string;
  perturbation_applied: string | null;
  storage_backend: string;
  claim: {
    claim_id: string;
    policy_id: string;
    domain: string;
    incident_date: string;
    incident_type: string;
    incident_description: string;
    estimated_amount_eur: number;
    policy: Record<string, unknown> | null;
    attachments: Array<{ path: string; type: string; exists: boolean }>;
    ingestion_issues: Array<{ code: string; file_path: string; message: string }>;
  };
  specialist_outputs: Record<SourceType, EvidenceItem[]>;
  evidence_store: EvidenceStore | null;
  decision: DecisionOutput | null;
  error_codes: string[];
  telemetry: AgentTelemetryItem[];
  review_item: HumanReviewItem | null;
}

export interface HumanReviewItem {
  id: string;
  claim_id: string;
  decision_id?: string | null;
  queue_type: "human_review" | "fraud_review";
  review_status: "pending" | "approved" | "rejected" | "need_more_docs";
  reviewer_name: string | null;
  reviewer_comment: string;
  final_decision: string | null;
  final_amount_eur: number | null;
  fraud_score?: number;
  citations?: string[];
  explanation?: string;
  created_at: string;
  reviewed_at?: string | null;
}

export interface ReviewDecisionPayload {
  review_status: "approved" | "rejected" | "need_more_docs";
  reviewer_name: string;
  reviewer_comment: string;
  final_decision?: "covered" | "not_covered" | "undetermined" | null;
  final_amount_eur?: number | null;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  storage_backend: string;
  storage_status: string;
  has_llm: boolean;
}

export interface EvaluationReportPayload {
  dataset_protocol: {
    holdout_size: number;
    holdout_ids: string;
    disjoint_from_dev_cases: boolean;
    execution_mode: string;
  };
  dev_synthetic_results: Array<{
    claim_id: string;
    expected_decision: string;
    predicted_decision: string;
    expected_route: string;
    predicted_route: string;
    expected_fraud_risk: string;
    predicted_fraud_risk: string;
    eligible_amount_eur: number | null;
    passed: boolean;
  }>;
  decision_and_routing: {
    total_cases: number;
    decision_accuracy: number;
    route_accuracy: number;
    automatic_route_precision: number;
    human_review_precision: number;
    fraud_review_precision: number;
    abstention_rate: number;
    invalid_citation_decision_rate: number;
    decisions_without_valid_citation: number;
  };
  fraud: {
    review_threshold: number;
    medium_threshold: number;
    confusion_matrix: { tp: number; fp: number; tn: number; fn: number };
    precision: number;
    recall: number;
    f1: number;
    score_distribution: {
      min: number;
      max: number;
      mean: number;
      median: number;
      bins: Record<string, number>;
    };
    false_positive_examples: Array<{
      claim_id: string;
      scenario: string;
      fraud_score: number;
      analysis: string;
    }>;
    false_negative_examples: Array<{
      claim_id: string;
      scenario: string;
      fraud_score: number;
      analysis: string;
    }>;
  };
  extraction_and_evidences: {
    overall_field_exact_match: number;
    per_field_exact_match: Record<string, number>;
    existing_citation_rate: number;
    supporting_citation_rate: number;
    schema_errors_count: number;
    regenerated_outputs_count: number;
  };
  exploitation: {
    avg_latency_ms: number;
    p95_latency_ms: number;
    agent_metrics: Record<
      string,
      {
        agent_name: string;
        calls: number;
        failures: number;
        retries: number;
        failure_rate: number;
        avg_latency_ms: number;
        max_latency_ms: number;
      }
    >;
    estimated_cost_usd_per_claim: number;
    estimated_cloud_llm_cost_usd_per_claim: number;
    degraded_mode_behavior: string;
  };
  perturbations: Array<{
    name: string;
    passed: boolean;
    observed_route: string | null;
    observed_error_codes: string[];
    needs_human_review: boolean;
    summary: string;
  }>;
  known_limitations: string[];
}

export interface MetricsResponse {
  report: EvaluationReportPayload;
  live_storage: {
    backend: string;
    persisted_claims_count: number;
    pending_reviews_count: number;
    logged_agent_runs_count: number;
  };
  status: string;
}
