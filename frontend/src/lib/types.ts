export type SourceType = "form" | "image" | "pdf" | "audio" | "contract";

export type ConsistencyStatus = "consistent" | "ambiguous" | "inconsistent";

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

export interface DecisionOutput {
  claim_id: string;
  decision: "covered" | "not_covered" | "undetermined";
  route: "automatic" | "human_review" | "fraud_review";
  fraud_score: number;
  fraud_signals: string[];
  eligible_amount_eur: number | null;
  citations: string[];
  confidence: number;
  needs_human_review: boolean;
  explanation: string;
  letter_draft?: string;
}

export interface HumanReviewItem {
  id: string;
  claim_id: string;
  queue_type: "human_review" | "fraud_review";
  review_status: "pending" | "approved" | "rejected" | "need_more_docs";
  fraud_score: number;
  reason: string;
  created_at: string;
}

export interface EvaluationSummary {
  decision_accuracy: number;
  invalid_citation_rate: number;
  fraud_f1: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  estimated_cost_usd: number;
}
