-- VeriClaim — Schema PostgreSQL / Supabase (idempotent)
-- Aligné sur contracts/evidence-store.schema.json, RESULTS_EXPECTATIONS.md et la revue humaine (HITL).

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS public.claims (
    claim_id TEXT PRIMARY KEY,
    policy_id TEXT,
    domain TEXT NOT NULL DEFAULT 'auto',
    status TEXT NOT NULL DEFAULT 'received',
    error_state TEXT,
    input_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.evidence_stores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES public.claims(claim_id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 1,
    payload JSONB NOT NULL,
    is_valid BOOLEAN NOT NULL DEFAULT TRUE,
    consistency_status TEXT NOT NULL DEFAULT 'consistent',
    fraud_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (claim_id, version)
);

CREATE TABLE IF NOT EXISTS public.decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES public.claims(claim_id) ON DELETE CASCADE,
    evidence_store_id UUID REFERENCES public.evidence_stores(id) ON DELETE SET NULL,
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

CREATE TABLE IF NOT EXISTS public.human_reviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES public.claims(claim_id) ON DELETE CASCADE,
    decision_id UUID REFERENCES public.decisions(id) ON DELETE SET NULL,
    queue_type TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending',
    reviewer_name TEXT,
    reviewer_comment TEXT NOT NULL DEFAULT '',
    final_decision TEXT,
    final_amount_eur DOUBLE PRECISION,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS public.agent_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT NOT NULL REFERENCES public.claims(claim_id) ON DELETE CASCADE,
    agent_name TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.claim_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id TEXT,
    policy_id TEXT NOT NULL,
    incident_date TEXT,
    estimate_ref TEXT,
    amount_eur DOUBLE PRECISION,
    damage_zone TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index sur statuts et clés étrangères
CREATE INDEX IF NOT EXISTS idx_claims_status ON public.claims (status);
CREATE INDEX IF NOT EXISTS idx_evidence_stores_claim_id ON public.evidence_stores (claim_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_decisions_claim_id ON public.decisions (claim_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_decisions_evidence_store_id ON public.decisions (evidence_store_id);
CREATE INDEX IF NOT EXISTS idx_human_reviews_status ON public.human_reviews (review_status, queue_type);
CREATE INDEX IF NOT EXISTS idx_human_reviews_claim_id ON public.human_reviews (claim_id);
CREATE INDEX IF NOT EXISTS idx_human_reviews_decision_id ON public.human_reviews (decision_id);
CREATE INDEX IF NOT EXISTS idx_agent_runs_claim_id ON public.agent_runs (claim_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_claim_history_policy_id ON public.claim_history (policy_id);
CREATE INDEX IF NOT EXISTS idx_claim_history_estimate_ref ON public.claim_history (estimate_ref);

-- RLS & accès Data API pour le prototype VeriClaim (100 % données synthétiques)
ALTER TABLE public.claims ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evidence_stores ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.human_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.claim_history ENABLE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.claims TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.evidence_stores TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.decisions TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.human_reviews TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.agent_runs TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.claim_history TO anon, authenticated, service_role;

DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'claims',
        'evidence_stores',
        'decisions',
        'human_reviews',
        'agent_runs',
        'claim_history'
    ]
    LOOP
        EXECUTE format(
            'DROP POLICY IF EXISTS "vericlaim_prototype_rw" ON public.%I;',
            tbl
        );
        EXECUTE format(
            'CREATE POLICY "vericlaim_prototype_rw" ON public.%I FOR ALL TO anon, authenticated USING (true) WITH CHECK (true);',
            tbl
        );
    END LOOP;
END
$$;
