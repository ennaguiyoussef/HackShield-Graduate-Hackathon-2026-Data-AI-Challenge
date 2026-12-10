"""Tests unitaires et bout-en-bout pour BlindArbiter, CitationValidator et LetterAgent (Carte 9)."""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

import pytest

from vericlaim.agents.arbiter import BlindArbiter
from vericlaim.agents.consistency import ConsistencyAuditorAgent
from vericlaim.agents.contract_rag import ContractRAGAgent, load_contract_clauses, load_policies
from vericlaim.agents.doc_agent import DocAgent
from vericlaim.agents.form_agent import FormAgent
from vericlaim.agents.fraud_agent import ExplainableFraudAgent
from vericlaim.agents.image_agent import ImageAgent
from vericlaim.agents.letter_agent import ClaimLetterAgent
from vericlaim.ingestion.loaders import load_claim_file, load_claims_batch
from vericlaim.orchestrator.pipeline import VeriClaimOrchestrator
from vericlaim.schemas.decision import (
    CoverageDecision,
    DecisionOutput,
    DecisionRoute,
    FraudRiskLevel,
)
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceStore
from vericlaim.validators.blind_arbiter_guard import (
    BlindArbiterBoundaryError,
    enforce_blind_boundary,
)
from vericlaim.validators.citation_validator import validate_citations

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = REPO_ROOT / "data" / "sample-claim"
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic-dataset"
CONTRACT_PATH = SYNTHETIC_DIR / "contracts" / "auto-policy-synthetic.md"
POLICIES_PATH = SYNTHETIC_DIR / "policies.json"
CLAIMS_PATH = SYNTHETIC_DIR / "claims.json"
EXPECTED_PATH = SYNTHETIC_DIR / "expected-results.json"


def test_blind_arbiter_runs_when_raw_files_are_deleted(tmp_path: Path) -> None:
    """Test minimal obligatoire : l'arbitre s'exécute même si les pièces brutes sont supprimées."""
    temp_claim_dir = tmp_path / "ephemeral-claim"
    shutil.copytree(SAMPLE_DIR, temp_claim_dir)

    claim = load_claim_file(temp_claim_dir / "claim.json")
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)

    # Phase extraction + analyse -> production de l'EvidenceStore
    prep_orch = VeriClaimOrchestrator(
        specialists=[FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)],
        contract_agent=ContractRAGAgent(),
        consistency_agent=ConsistencyAuditorAgent(),
        fraud_agent=ExplainableFraudAgent(),
    )
    prep_res = asyncio.run(
        prep_orch.run(claim, policy=policies["POL-SYN-AUTO-001"], clauses=clauses)
    )
    assert prep_res.evidence_store is not None

    # SUPPRESSION PHYSIQUE de toutes les pièces brutes sur le disque
    shutil.rmtree(temp_claim_dir)
    assert not temp_claim_dir.exists()

    # L'arbitre aveugle et le rédacteur de lettre doivent fonctionner sans accès aux pièces brutes
    decision = asyncio.run(BlindArbiter().adjudicate(prep_res.evidence_store, clauses))
    letter = asyncio.run(ClaimLetterAgent().draft(decision, prep_res.evidence_store))

    assert decision.decision == CoverageDecision.COVERED
    assert decision.route == DecisionRoute.AUTOMATIC
    assert decision.eligible_amount_eur == 1550.0
    assert "C-01" in decision.citations and "C-05" in decision.citations
    assert letter.tone == "approval"
    assert "1550.00 EUR" in letter.body


def test_blind_boundary_rejects_raw_claim_input() -> None:
    claim = load_claim_file(SAMPLE_DIR / "claim.json")
    with pytest.raises(BlindArbiterBoundaryError):
        enforce_blind_boundary(claim)


def test_citation_validator_rejects_hallucinated_and_semantic_mismatch() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    expected_store = EvidenceStore.model_validate(
        json.loads((SAMPLE_DIR / "expected-evidence-store.json").read_text(encoding="utf-8"))
    )

    # 1. Citation inexistante -> citation_invalid + action regenerate (tentative 1)
    bad_decision = DecisionOutput(
        claim_id="CLM-DEMO-001",
        decision=CoverageDecision.COVERED,
        route=DecisionRoute.AUTOMATIC,
        fraud_risk=FraudRiskLevel.LOW,
        fraud_score=0.12,
        eligible_amount_eur=1550.0,
        citations=["C-01", "C-99", "ev-hallucinated-001"],
        confidence=0.9,
        needs_human_review=False,
        explanation="Test citation inventee.",
    )
    res_1 = validate_citations(bad_decision, expected_store, clauses, attempt=1, max_attempts=2)
    assert res_1.is_valid is False
    assert res_1.error_code == PipelineErrorCode.CITATION_INVALID
    assert set(res_1.invalid_citations) == {"C-99", "ev-hallucinated-001"}
    assert res_1.action == "regenerate"

    # 2. Même échec à la dernière tentative -> escalate_hitl
    res_2 = validate_citations(bad_decision, expected_store, clauses, attempt=2, max_attempts=2)
    assert res_2.is_valid is False
    assert res_2.action == "escalate_hitl"

    # 3. Incohérence sémantique : C-02 citée pour une décision 'covered'
    sem_bad = bad_decision.model_copy(
        update={"citations": ["C-02", "ev-form-incident-date"]}
    )
    res_sem = validate_citations(sem_bad, expected_store, clauses)
    assert res_sem.is_valid is False
    assert res_sem.error_code == PipelineErrorCode.CITATION_INVALID
    assert len(res_sem.semantic_issues) >= 1


def test_full_pipeline_matches_all_four_synthetic_expected_results() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    claims = load_claims_batch(CLAIMS_PATH)
    expected_map = {
        row["claim_id"]: row
        for row in json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    }

    orchestrator = VeriClaimOrchestrator(
        specialists=[FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)],
        contract_agent=ContractRAGAgent(),
        consistency_agent=ConsistencyAuditorAgent(),
        fraud_agent=ExplainableFraudAgent(),
        arbiter_agent=BlindArbiter(),
        letter_agent=ClaimLetterAgent(),
    )

    for claim in claims:
        res = asyncio.run(
            orchestrator.run(claim, policy=policies[claim.policy_id], clauses=clauses)
        )
        assert res.decision is not None, f"Pas de decision pour {claim.claim_id}"
        assert res.evidence_store is not None
        assert res.decision.letter_draft is not None

        exp = expected_map[claim.claim_id]
        dec = res.decision

        assert dec.decision.value == exp["coverage_decision"], f"Decision mismatch sur {claim.claim_id}"
        assert dec.route.value == exp["route"], f"Route mismatch sur {claim.claim_id}"
        assert dec.fraud_risk.value == exp["fraud_risk"], f"Fraud risk mismatch sur {claim.claim_id}"

        for req_clause in exp["required_citations"]:
            assert req_clause in dec.citations, (
                f"Clause requise {req_clause} absente pour {claim.claim_id}: {dec.citations}"
            )

        # Validation 3 niveaux de toutes les citations produites
        cit_check = validate_citations(dec, res.evidence_store, clauses)
        assert cit_check.is_valid is True, f"Citations invalides sur {claim.claim_id}: {cit_check}"

        # Vérifications spécifiques par cas
        if claim.claim_id == "CLM-SYN-001":
            assert dec.eligible_amount_eur == 1550.0  # 1850 - 300 EUR franchise C-05
            assert dec.letter_draft.tone == "approval"
            assert "1550.00 EUR" in dec.letter_draft.body
        elif claim.claim_id == "CLM-SYN-002":
            assert dec.eligible_amount_eur is None
            assert dec.needs_human_review is True
            assert dec.letter_draft.tone == "request_documents"
        elif claim.claim_id == "CLM-SYN-003":
            assert dec.eligible_amount_eur is None
            assert dec.needs_human_review is True
            assert dec.letter_draft.tone == "under_review"
            assert "fraudeur" not in dec.letter_draft.body.lower()
        elif claim.claim_id == "CLM-SYN-004":
            assert dec.eligible_amount_eur == 0.0
            assert dec.needs_human_review is False
            assert dec.letter_draft.tone == "decline"