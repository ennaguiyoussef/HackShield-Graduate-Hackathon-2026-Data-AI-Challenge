"""Tests unitaires des schémas Pydantic v2, du validateur EvidenceStore et des contrats d'agents."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from vericlaim.agents.base import (
    BlindArbiterAgent,
    ConsistencyAgent,
    ConsistencyOutput,
    ContractReasoningAgent,
    ContractReasoningOutput,
    ExtractionOutput,
    FraudAgent,
    FraudOutput,
    LetterAgent,
    SpecialistAgent,
)
from vericlaim.config import Settings
from vericlaim.schemas import (
    Attachment,
    AttachmentType,
    ClaimInput,
    ConsistencyAssessment,
    ConsistencyStatus,
    ContractClause,
    CoverageDecision,
    DecisionOutput,
    DecisionRoute,
    EvidenceItem,
    EvidenceStore,
    FraudAssessment,
    FraudRiskLevel,
    HumanReviewItem,
    IngestionIssue,
    IngestionIssueCode,
    LetterDraft,
    PipelineErrorCode,
    PipelineResult,
    PolicyInput,
    SourceType,
)
from vericlaim.validators import (
    EvidenceStoreValidationError,
    validate_evidence_store,
)

ROOT = Path(__file__).resolve().parents[2]


class SchemasAndValidatorTest(unittest.TestCase):
    """Couvre les règles contractuelles strictes de la Carte 2."""

    def test_expected_evidence_store_passes_schema_and_pydantic(self) -> None:
        raw = json.loads(
            (ROOT / "data" / "sample-claim" / "expected-evidence-store.json").read_text(
                encoding="utf-8"
            )
        )
        result = validate_evidence_store(raw)
        self.assertTrue(result.is_valid, f"Erreurs inattendues: {result.errors}")
        self.assertEqual(result.errors, [])
        self.assertIsNotNone(result.evidence_store)
        assert result.evidence_store is not None
        self.assertEqual(result.evidence_store.claim_id, "CLM-DEMO-001")
        self.assertEqual(len(result.evidence_store.evidences), 6)
        self.assertIn("ev-form-incident-date", result.evidence_store.evidence_ids())
        self.assertIsNotNone(result.evidence_store.get_evidence("ev-pdf-estimate-amount"))
        self.assertEqual(len(result.evidence_store.by_source_type(SourceType.IMAGE)), 3)

    def test_to_contract_dict_omits_none_and_validates(self) -> None:
        store = EvidenceStore(
            claim_id="CLM-MIN-001",
            evidences=[
                EvidenceItem(
                    evidence_id="ev-form-01",
                    source_type=SourceType.FORM,
                    claim="Incident declaré le 2026-11-17.",
                    confidence=1.0,
                )
            ],
        )
        contract_dict = store.to_contract_dict()
        self.assertNotIn("source_ref", contract_dict["evidences"][0])
        self.assertNotIn("attributes", contract_dict["evidences"][0])
        result = validate_evidence_store(contract_dict)
        self.assertTrue(result.is_valid, f"Erreurs inattendues: {result.errors}")

    def test_invalid_evidence_id_and_duplicates_rejected(self) -> None:
        for bad_id in ("BAD-ID", "ev_underscore", "ev-UPPER", "123"):
            with self.subTest(bad_id=bad_id), self.assertRaises(ValidationError):
                EvidenceItem(
                    evidence_id=bad_id,
                    source_type=SourceType.FORM,
                    claim="Test",
                    confidence=0.9,
                )

        with self.assertRaises(ValidationError):
            EvidenceStore(
                claim_id="CLM-DUP-001",
                evidences=[
                    EvidenceItem(
                        evidence_id="ev-dup-01",
                        source_type=SourceType.FORM,
                        claim="A",
                        confidence=0.8,
                    ),
                    EvidenceItem(
                        evidence_id="ev-dup-01",
                        source_type=SourceType.PDF,
                        claim="B",
                        confidence=0.8,
                    ),
                ],
            )

    def test_invalid_ranges_enums_and_raise_on_error(self) -> None:
        bad_payloads = [
            {
                "claim_id": "CLM-1",
                "domain": "home",
                "evidences": [],
                "fraud": {"score": 0.1, "signals": []},
                "consistency": {"status": "consistent", "issues": []},
            },
            {
                "claim_id": "CLM-1",
                "domain": "auto",
                "evidences": [],
                "fraud": {"score": 1.2, "signals": []},
                "consistency": {"status": "consistent", "issues": []},
            },
            {
                "claim_id": "CLM-1",
                "domain": "auto",
                "evidences": [],
                "fraud": {"score": 0.1, "signals": []},
                "consistency": {"status": "invalid_status", "issues": []},
            },
            {
                "claim_id": "CLM-1",
                "domain": "auto",
                "evidences": [
                    {
                        "evidence_id": "ev-ok-01",
                        "source_type": "video",
                        "claim": "Bad source",
                        "confidence": 0.5,
                    }
                ],
                "fraud": {"score": 0.1, "signals": []},
                "consistency": {"status": "consistent", "issues": []},
            },
            {
                "claim_id": "CLM-1",
                "domain": "auto",
                "evidences": [
                    {
                        "evidence_id": "ev-ok-01",
                        "source_type": "form",
                        "claim": "Out of bounds confidence",
                        "confidence": -0.1,
                    }
                ],
                "fraud": {"score": 0.1, "signals": []},
                "consistency": {"status": "consistent", "issues": []},
            },
        ]
        for idx, payload in enumerate(bad_payloads):
            with self.subTest(case=idx):
                result = validate_evidence_store(payload)
                self.assertFalse(result.is_valid)
                self.assertGreater(len(result.errors), 0)
                with self.assertRaises(EvidenceStoreValidationError):
                    validate_evidence_store(payload, raise_on_error=True)

    def test_claim_and_policy_models_support_sample_and_synthetic_formats(self) -> None:
        sample_raw = json.loads(
            (ROOT / "data" / "sample-claim" / "claim.json").read_text(encoding="utf-8")
        )
        sample_policy = PolicyInput.model_validate(sample_raw["policy"])
        self.assertEqual(sample_policy.coverage, ["dommages collision"])

        claim = ClaimInput(
            claim_id=sample_raw["claim_id"],
            domain=sample_raw["domain"],
            policy_id=sample_policy.policy_id,
            policy=sample_policy,
            declared_at=sample_raw["declared_at"],
            incident_date=sample_raw["incident"]["date"],
            incident_type="collision",
            incident_description=sample_raw["incident"]["description"],
            incident_location=sample_raw["incident"]["location"],
            estimated_amount_eur=sample_raw["incident"]["estimated_amount_eur"],
            attachments=[
                Attachment(
                    raw_path=att["path"],
                    resolved_path=(ROOT / "data" / "sample-claim" / att["path"]).resolve(),
                    file_type=AttachmentType(att["type"]),
                    exists=True,
                    is_readable=True,
                )
                for att in sample_raw["attachments"]
            ],
            raw_data=sample_raw,
        )
        self.assertEqual(claim.claim_id, "CLM-DEMO-001")
        self.assertEqual(len(claim.attachments), 4)
        self.assertFalse(claim.has_critical_issues)

    def test_ingestion_issue_mapping_and_critical_flag(self) -> None:
        self.assertEqual(
            IngestionIssueCode.UNREADABLE_FILE.to_pipeline_error(),
            PipelineErrorCode.LOW_QUALITY,
        )
        self.assertEqual(
            IngestionIssueCode.MISSING_FILE.to_pipeline_error(),
            PipelineErrorCode.NEEDS_HUMAN_REVIEW,
        )
        self.assertEqual(
            IngestionIssueCode.INVALID_CLAIM_FORMAT.to_pipeline_error(),
            PipelineErrorCode.INVALID_INPUT,
        )
        claim = ClaimInput(
            claim_id="CLM-ERR-01",
            policy_id="POL-001",
            issues=[
                IngestionIssue(
                    code=IngestionIssueCode.MISSING_FILE,
                    file_path="missing.pdf",
                    message="Pièce manquante",
                )
            ],
        )
        self.assertTrue(claim.has_critical_issues)

    def test_decision_output_and_pipeline_models_align_with_expectations(self) -> None:
        decision = DecisionOutput(
            claim_id="CLM-SYN-001",
            decision=CoverageDecision.COVERED,
            route=DecisionRoute.AUTOMATIC,
            fraud_risk=FraudRiskLevel.LOW,
            fraud_score=0.12,
            fraud_signals=[],
            eligible_amount_eur=1550,
            citations=["ev-form-incident-date", "ev-pdf-estimate-amount", "C-01", "C-05"],
            confidence=0.91,
            needs_human_review=False,
            explanation=(
                "Collision couverte. Le montant eligible est le devis de 1850 EUR "
                "moins la franchise de 300 EUR."
            ),
            letter_draft=LetterDraft(
                claim_id="CLM-SYN-001",
                subject="Décision de prise en charge — CLM-SYN-001",
                body="Montant retenu : 1550 EUR après franchise de 300 EUR (C-05).",
                tone="approval",
                citations=["C-01", "C-05"],
            ),
        )
        self.assertEqual(decision.eligible_amount_eur, 1550)
        review = HumanReviewItem(
            review_id="rev-001",
            claim_id="CLM-SYN-002",
            queue_type="human_review",
            fraud_score=0.0,
            reason="Devis manquant (C-03)",
        )
        self.assertEqual(review.review_status, "pending")
        pipeline_res = PipelineResult(
            claim_id="CLM-SYN-001",
            status="completed",
            decision=decision,
        )
        self.assertEqual(pipeline_res.status, "completed")

    def test_settings_masks_secrets_in_repr(self) -> None:
        settings = Settings(
            llm_api_key="sk-secret-test-key",
            supabase_anon_key="anon-secret-token",
            langfuse_secret_key="lf-secret-token",
        )
        rendered = repr(settings)
        self.assertNotIn("sk-secret-test-key", rendered)
        self.assertNotIn("anon-secret-token", rendered)
        self.assertNotIn("lf-secret-token", rendered)

    def test_frozen_agent_contracts_instantiate(self) -> None:
        ext = ExtractionOutput(error_codes=[PipelineErrorCode.LOW_QUALITY])
        cr = ContractReasoningOutput(applicable_clauses=["C-01", "C-05"], deductible_eur=300.0)
        cons = ConsistencyOutput(
            consistency=ConsistencyAssessment(status=ConsistencyStatus.AMBIGUOUS, issues=["missing"])
        )
        fraud = FraudOutput(
            fraud=FraudAssessment(score=0.75, signals=["contradiction date"]),
            fraud_risk=FraudRiskLevel.HIGH,
        )
        clause = ContractClause(clause_id="C-01", title="Collision", text="Covered.")
        self.assertEqual(ext.error_codes, [PipelineErrorCode.LOW_QUALITY])
        self.assertEqual(cr.deductible_eur, 300.0)
        self.assertEqual(cons.consistency.status, ConsistencyStatus.AMBIGUOUS)
        self.assertEqual(fraud.fraud_risk, FraudRiskLevel.HIGH)
        self.assertEqual(clause.clause_id, "C-01")
        for proto in (
            SpecialistAgent,
            ContractReasoningAgent,
            ConsistencyAgent,
            FraudAgent,
            BlindArbiterAgent,
            LetterAgent,
        ):
            self.assertIsNotNone(proto)


if __name__ == "__main__":
    unittest.main()
