"""Tests d'intégration (Carte 10) : 4 cas synthétiques + CLM-DEMO-001 + perturbations + arbitre aveugle."""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

from vericlaim.agents.arbiter import BlindArbiter
from vericlaim.agents.consistency import ConsistencyAuditorAgent
from vericlaim.agents.contract_rag import ContractRAGAgent, load_contract_clauses, load_policies
from vericlaim.agents.doc_agent import DocAgent
from vericlaim.agents.form_agent import FormAgent
from vericlaim.agents.fraud_agent import ExplainableFraudAgent
from vericlaim.agents.image_agent import ImageAgent
from vericlaim.agents.letter_agent import ClaimLetterAgent
from vericlaim.evaluation.perturbations import PerturbationType, apply_perturbation_to_claim_dir
from vericlaim.ingestion.loaders import load_claim_file, load_claims_batch
from vericlaim.orchestrator.pipeline import VeriClaimOrchestrator
from vericlaim.schemas.claim import ContractClause
from vericlaim.schemas.decision import (
    CoverageDecision,
    DecisionOutput,
    DecisionRoute,
    FraudRiskLevel,
)
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import ConsistencyStatus, EvidenceStore
from vericlaim.validators.citation_validator import validate_citations

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = REPO_ROOT / "data" / "sample-claim"
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic-dataset"
CONTRACT_PATH = SYNTHETIC_DIR / "contracts" / "auto-policy-synthetic.md"
POLICIES_PATH = SYNTHETIC_DIR / "policies.json"
CLAIMS_PATH = SYNTHETIC_DIR / "claims.json"
EXPECTED_PATH = SYNTHETIC_DIR / "expected-results.json"


def _build_full_orchestrator() -> VeriClaimOrchestrator:
    return VeriClaimOrchestrator(
        specialists=[FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)],
        contract_agent=ContractRAGAgent(),
        consistency_agent=ConsistencyAuditorAgent(),
        fraud_agent=ExplainableFraudAgent(),
        arbiter_agent=BlindArbiter(),
        letter_agent=ClaimLetterAgent(),
    )


def test_four_synthetic_cases_and_demo_claim_match_expectations() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    claims = load_claims_batch(CLAIMS_PATH)
    expected = {
        row["claim_id"]: row
        for row in json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    }

    orchestrator = _build_full_orchestrator()

    # 1. Vérification des 4 cas synthétiques CLM-SYN-001..004
    assert len(claims) == 4
    for claim in claims:
        res = asyncio.run(
            orchestrator.run(claim, policy=policies[claim.policy_id], clauses=clauses)
        )
        assert res.decision is not None
        assert res.evidence_store is not None
        exp = expected[claim.claim_id]
        assert res.decision.decision.value == exp["coverage_decision"]
        assert res.decision.route.value == exp["route"]
        assert res.decision.fraud_risk.value == exp["fraud_risk"]
        for req in exp["required_citations"]:
            assert req in res.decision.citations
        assert validate_citations(res.decision, res.evidence_store, clauses).is_valid

    # 2. Vérification du cas de démonstration CLM-DEMO-001 (1850 - 300 = 1550 EUR)
    demo_claim = load_claim_file(SAMPLE_DIR / "claim.json")
    demo_res = asyncio.run(
        orchestrator.run(demo_claim, policy=policies["POL-SYN-AUTO-001"], clauses=clauses)
    )
    assert demo_res.decision is not None
    assert demo_res.decision.decision == CoverageDecision.COVERED
    assert demo_res.decision.route == DecisionRoute.AUTOMATIC
    assert demo_res.decision.fraud_risk == FraudRiskLevel.LOW
    assert demo_res.decision.eligible_amount_eur == 1550.0
    assert "C-01" in demo_res.decision.citations and "C-05" in demo_res.decision.citations


def test_perturbations_deleted_file_modified_date_and_corrupted_file(tmp_path: Path) -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    policy = policies["POL-SYN-AUTO-001"]
    orchestrator = _build_full_orchestrator()

    # Perturbation 1 : pièce supprimée -> revue humaine requise, non assimilé à une fraude
    deleted_case = apply_perturbation_to_claim_dir(
        SAMPLE_DIR,
        tmp_path / "perturbed_deleted",
        PerturbationType.DELETED_ATTACHMENT,
    )
    res_del = asyncio.run(orchestrator.run(deleted_case.claim, policy=policy, clauses=clauses))
    assert res_del.decision is not None
    assert res_del.decision.needs_human_review is True
    assert res_del.decision.route == DecisionRoute.HUMAN_REVIEW
    assert res_del.decision.fraud_risk in (FraudRiskLevel.LOW, FraudRiskLevel.UNKNOWN)

    # Perturbation 2 : date du devis antérieure à la date du sinistre -> incohérence & revue fraude
    date_case = apply_perturbation_to_claim_dir(
        SAMPLE_DIR,
        tmp_path / "perturbed_date",
        PerturbationType.MODIFIED_DATE_CONTRADICTION,
        corrupted_date="2025-01-01",
    )
    res_date = asyncio.run(orchestrator.run(date_case.claim, policy=policy, clauses=clauses))
    assert res_date.evidence_store is not None
    assert res_date.evidence_store.consistency.status == ConsistencyStatus.INCONSISTENT
    assert res_date.decision is not None
    assert res_date.decision.needs_human_review is True
    assert res_date.decision.route == DecisionRoute.FRAUD_REVIEW

    # Perturbation 3 : fichier corrompu / illisible -> low_quality & revue humaine
    corrupt_case = apply_perturbation_to_claim_dir(
        SAMPLE_DIR,
        tmp_path / "perturbed_corrupt",
        PerturbationType.CORRUPTED_ATTACHMENT,
    )
    res_corrupt = asyncio.run(orchestrator.run(corrupt_case.claim, policy=policy, clauses=clauses))
    assert PipelineErrorCode.LOW_QUALITY in res_corrupt.error_codes
    assert res_corrupt.decision is not None
    assert res_corrupt.decision.needs_human_review is True


def test_dedicated_citation_invalid_rejection_in_pipeline() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    demo_claim = load_claim_file(SAMPLE_DIR / "claim.json")

    class _ForgedCitationArbiter:
        name = "forged_citation_arbiter"

        async def adjudicate(
            self, evidence_store: EvidenceStore, clauses: list[ContractClause]
        ) -> DecisionOutput:
            return DecisionOutput(
                claim_id=evidence_store.claim_id,
                decision=CoverageDecision.COVERED,
                route=DecisionRoute.AUTOMATIC,
                fraud_risk=FraudRiskLevel.LOW,
                fraud_score=0.1,
                eligible_amount_eur=1550.0,
                citations=["C-01", "ev-invented-does-not-exist"],
                confidence=0.95,
                needs_human_review=False,
                explanation="Décision avec preuve inventée.",
            )

    orch = VeriClaimOrchestrator(
        specialists=[FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)],
        arbiter_agent=_ForgedCitationArbiter(),
        max_citation_retries=0,
    )
    res = asyncio.run(orch.run(demo_claim, clauses=clauses))
    assert PipelineErrorCode.CITATION_INVALID in res.error_codes
    assert PipelineErrorCode.NEEDS_HUMAN_REVIEW in res.error_codes
    assert res.decision is not None
    assert res.decision.decision == CoverageDecision.UNDETERMINED
    assert res.decision.route == DecisionRoute.HUMAN_REVIEW
    assert res.decision.needs_human_review is True


def test_dedicated_blind_arbiter_without_any_raw_files(tmp_path: Path) -> None:
    isolated_dir = tmp_path / "to_destroy"
    shutil.copytree(SAMPLE_DIR, isolated_dir)
    claim = load_claim_file(isolated_dir / "claim.json")
    clauses = load_contract_clauses(CONTRACT_PATH)

    extractor = VeriClaimOrchestrator(
        specialists=[FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)],
        contract_agent=ContractRAGAgent(),
        consistency_agent=ConsistencyAuditorAgent(),
        fraud_agent=ExplainableFraudAgent(),
    )
    extracted = asyncio.run(extractor.run(claim, clauses=clauses))
    assert extracted.evidence_store is not None

    # Destruction complète du dossier brut avant l'appel à l'arbitre
    shutil.rmtree(isolated_dir)
    assert not isolated_dir.exists()

    decision = asyncio.run(BlindArbiter().adjudicate(extracted.evidence_store, clauses))
    letter = asyncio.run(ClaimLetterAgent().draft(decision, extracted.evidence_store))

    assert decision.claim_id == "CLM-DEMO-001"
    assert decision.decision == CoverageDecision.COVERED
    assert decision.eligible_amount_eur == 1550.0
    assert letter.tone == "approval"