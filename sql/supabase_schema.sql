-- VeriClaim — Schema PostgreSQL / Supabase (idempotent)
-- Aligné sur contracts/evidence-store.schema.json, RESULTS_EXPECTATIONS.md et la revue humaine (HITL).

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    policy_id TEXT,
    domain TEXT NOT NULL DEFAULT 'auto',
    status TEXT NOT NULL DEFAULT 'received',
    error_state TEXT,
    input_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS evidence_stores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 1,
    payload JSONB NOT NULL,
    is_valid BOOLEAN NOT NULL DEFAULT TRUE,
    consistency_status TEXT NOT NULL DEFAULT 'consistent',
    fraud_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (claim_id, version)
);

CREATE TABLE IF NOT EXISTS decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    evidence_store_id UUID REFERENCES evidence_stores(id) ON DELETE SET NULL,
    decision TEXT NOT NULL,
    route TEXT NOT NULL,
    eligible_amount_eur DOUBLE PRECISION,
    fraud_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    fraud_signals JSONB NOT NULL DEFAULT '[]'::jsonb,
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    citations_valid BOOLEAN NOT NULL DEFAULT TRUE,
    regeneration_count INTEGER NOT NULL DEFAULT 0,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    needs_human_review BOOLEAN NOT NULL DEFAULT FALSE,
    explanation TEXT NOT NULL DEFAULT '',
    letter_draft TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS human_reviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    decision_id UUID REFERENCES decisions(id) ON DELETE SET NULL,
    queue_type TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending',
    reviewer_name TEXT,
    reviewer_comment TEXT NOT NULL DEFAULT '',
    final_decision TEXT,
    final_amount_eur DOUBLE PRECISION,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    agent_name TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS claim_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT,
    policy_id TEXT NOT NULL,
    incident_date TEXT,
    estimate_ref TEXT,
    amount_eur DOUBLE PRECISION,
    damage_zone TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_claims_status ON claims (status);
CREATE INDEX IF NOT EXISTS idx_evidence_stores_claim_id ON evidence_stores (claim_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_decisions_claim_id ON decisions (claim_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_human_reviews_status ON human_reviews (review_status, queue_type);
CREATE INDEX IF NOT EXISTS idx_agent_runs_claim_id ON agent_runs (claim_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_claim_history_policy_id ON claim_history (policy_id);
CREATE INDEX IF NOT EXISTS idx_claim_history_estimate_ref ON claim_history (estimate_ref);

