"""Tests unitaires pour ConsistencyAuditorAgent et ExplainableFraudAgent (Carte 8)."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from vericlaim.agents.consistency import ConsistencyAuditorAgent
from vericlaim.agents.contract_rag import ContractRAGAgent, load_contract_clauses, load_policies
from vericlaim.agents.doc_agent import DocAgent
from vericlaim.agents.form_agent import FormAgent
from vericlaim.agents.fraud_agent import FRAUD_REVIEW_THRESHOLD, ExplainableFraudAgent
from vericlaim.agents.image_agent import ImageAgent
from vericlaim.ingestion.loaders import load_claim_file, load_claims_batch
from vericlaim.schemas.decision import FraudRiskLevel
from vericlaim.schemas.evidence_store import ConsistencyStatus, EvidenceStore

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_CLAIM_PATH = REPO_ROOT / "data" / "sample-claim" / "claim.json"
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic-dataset"
CONTRACT_PATH = SYNTHETIC_DIR / "contracts" / "auto-policy-synthetic.md"
POLICIES_PATH = SYNTHETIC_DIR / "policies.json"
CLAIMS_PATH = SYNTHETIC_DIR / "claims.json"

EVIDENCE_ID_RE = re.compile(r"\bev-[a-z0-9-]+\b")

# Mots accusatoires strictement interdits dans les signaux (Clause C-04)
FORBIDDEN_ACCUSATORY_PHRASES = (
    "fraude prouvee",
    "fraude confirmee",
    "est une fraude",
    "fraudeur",
    "falsifie",
    "escroquerie",
)


def _build_enriched_store(claim, policy=None, clauses=None) -> EvidenceStore:
    evidences = []
    for agent in (FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)):
        evidences.extend(asyncio.run(agent.extract(claim)).evidences)
    store = EvidenceStore(claim_id=claim.claim_id, evidences=evidences)
    if policy is not None and clauses is not None:
        contract_out = asyncio.run(ContractRAGAgent().analyze(store, policy, clauses))
        store = store.model_copy(update={"evidences": store.evidences + contract_out.evidences})
    return store


def test_syn_003_detects_amount_and_date_contradictions_with_neutral_high_risk() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    claims = {c.claim_id: c for c in load_claims_batch(CLAIMS_PATH)}

    claim = claims["CLM-SYN-003"]
    store = _build_enriched_store(claim, policies[claim.policy_id], clauses)

    cons_out = asyncio.run(ConsistencyAuditorAgent().audit(store))
    assert cons_out.consistency.status == ConsistencyStatus.INCONSISTENT
    joined_issues = " ".join(cons_out.consistency.issues).lower()
    assert "9800" in joined_issues and "1850" in joined_issues
    assert "2026-11-18" in joined_issues and "2026-11-25" in joined_issues

    store = store.model_copy(update={"consistency": cons_out.consistency})
    fraud_out = asyncio.run(ExplainableFraudAgent().score(store))

    assert fraud_out.fraud_risk == FraudRiskLevel.HIGH
    assert fraud_out.fraud.score >= FRAUD_REVIEW_THRESHOLD
    assert len(fraud_out.fraud.signals) >= 2

    # Chaque signal factuel doit citer des evidence_id valides de l'EvidenceStore
    valid_ids = store.evidence_ids()
    cited_anywhere: set[str] = set()
    for signal in fraud_out.fraud.signals:
        found = set(EVIDENCE_ID_RE.findall(signal))
        assert found.issubset(valid_ids), f"Citation hors EvidenceStore : {found - valid_ids}"
        cited_anywhere |= found

        # Vérification stricte de la formulation neutre
        lower_sig = signal.lower()
        for forbidden in FORBIDDEN_ACCUSATORY_PHRASES:
            assert forbidden not in lower_sig, f"Formulation accusatoire interdite: '{forbidden}'"

    assert {"ev-form-estimated-amount", "ev-pdf-estimate-amount", "ev-form-incident-date", "ev-pdf-estimate-date"}.issubset(
        cited_anywhere
    )
    assert any("non une preuve de fraude" in s.lower() for s in fraud_out.fraud.signals)


def test_syn_002_missing_document_is_ambiguous_and_unknown_never_fraud() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    claims = {c.claim_id: c for c in load_claims_batch(CLAIMS_PATH)}

    claim = claims["CLM-SYN-002"]
    store = _build_enriched_store(claim, policies[claim.policy_id], clauses)

    cons_out = asyncio.run(ConsistencyAuditorAgent().audit(store))
    assert cons_out.consistency.status == ConsistencyStatus.AMBIGUOUS
    assert "pdf" in cons_out.missing_modalities

    store = store.model_copy(update={"consistency": cons_out.consistency})
    fraud_out = asyncio.run(ExplainableFraudAgent().score(store))

    assert fraud_out.fraud_risk == FraudRiskLevel.UNKNOWN
    assert fraud_out.fraud.score == 0.0
    assert any("clause c-03" in s.lower() for s in fraud_out.fraud.signals)


def test_syn_001_and_sample_claim_are_consistent_with_low_fraud_risk() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    claims = {c.claim_id: c for c in load_claims_batch(CLAIMS_PATH)}

    for claim, policy in (
        (claims["CLM-SYN-001"], policies["POL-SYN-AUTO-001"]),
        (load_claim_file(SAMPLE_CLAIM_PATH), None),
    ):
        store = _build_enriched_store(claim, policy, clauses if policy else None)
        cons_out = asyncio.run(ConsistencyAuditorAgent().audit(store))
        assert cons_out.consistency.status == ConsistencyStatus.CONSISTENT
        assert cons_out.missing_modalities == []

        store = store.model_copy(update={"consistency": cons_out.consistency})
        fraud_out = asyncio.run(ExplainableFraudAgent().score(store))
        assert fraud_out.fraud_risk == FraudRiskLevel.LOW
        assert fraud_out.fraud.score < 0.30


def test_syn_004_excluded_mechanical_failure_has_low_fraud_risk() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    claims = {c.claim_id: c for c in load_claims_batch(CLAIMS_PATH)}

    claim = claims["CLM-SYN-004"]
    store = _build_enriched_store(claim, policies[claim.policy_id], clauses)

    cons_out = asyncio.run(ConsistencyAuditorAgent().audit(store))
    assert cons_out.consistency.status == ConsistencyStatus.CONSISTENT

    store = store.model_copy(update={"consistency": cons_out.consistency})
    fraud_out = asyncio.run(ExplainableFraudAgent().score(store))
    assert fraud_out.fraud_risk == FraudRiskLevel.LOW
    assert fraud_out.fraud.score < 0.30