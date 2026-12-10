"""Tests unitaires pour la validation, classification et l'orchestrateur déterministe (Carte 6)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from vericlaim.agents.base import ExtractionOutput
from vericlaim.ingestion.classifier import classify_claim_domain
from vericlaim.ingestion.loaders import load_claim_file
from vericlaim.ingestion.validator import validate_claim_input
from vericlaim.orchestrator.pipeline import VeriClaimOrchestrator, compute_agent_metrics
from vericlaim.schemas.claim import Attachment, AttachmentType, ClaimInput, ContractClause
from vericlaim.schemas.decision import (
    CoverageDecision,
    DecisionOutput,
    DecisionRoute,
    FraudRiskLevel,
)
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceItem, EvidenceStore, SourceType

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_CLAIM_PATH = REPO_ROOT / "data" / "sample-claim" / "claim.json"


class _SlowSpecialist:
    """Spécialiste factice vérifiant l'exécution parallèle asyncio."""

    def __init__(self, name: str, ev_id: str, delay: float = 0.05) -> None:
        self.name = name
        self._ev_id = ev_id
        self._delay = delay

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        await asyncio.sleep(self._delay)
        return ExtractionOutput(
            evidences=[
                EvidenceItem(
                    evidence_id=self._ev_id,
                    source_type=SourceType.FORM,
                    source_ref="claim.json#/incident/date",
                    claim=f"Preuve produite par {self.name}.",
                    confidence=0.95,
                )
            ]
        )


class _FlakySpecialist:
    """Échoue au premier appel puis réussit au retry déterministe."""

    name = "flaky_agent"

    def __init__(self) -> None:
        self.calls = 0

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("Erreur transitoire simulée")
        return ExtractionOutput(
            evidences=[
                EvidenceItem(
                    evidence_id="ev-form-recovered",
                    source_type=SourceType.FORM,
                    source_ref="claim.json#/incident/description",
                    claim="Preuve récupérée après retry déterministe.",
                    confidence=0.9,
                )
            ]
        )


class _CrashingSpecialist:
    """Échoue systématiquement pour tester l'isolation des pannes."""

    name = "crashing_agent"

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        raise ValueError("Crash définitif du spécialiste")


class _HallucinatingArbiter:
    """Arbitre factice qui invente un `evidence_id` inexistant."""

    name = "hallucinating_arbiter"

    def __init__(self, recover_on_second_call: bool = False) -> None:
        self.calls = 0
        self._recover = recover_on_second_call

    async def adjudicate(
        self, evidence_store: EvidenceStore, clauses: list[ContractClause]
    ) -> DecisionOutput:
        self.calls += 1
        valid_ids = sorted(evidence_store.evidence_ids())
        citations = [valid_ids[0]] if (self._recover and self.calls >= 2 and valid_ids) else ["ev-hallucinated-999"]
        return DecisionOutput(
            claim_id=evidence_store.claim_id,
            decision=CoverageDecision.COVERED,
            route=DecisionRoute.AUTOMATIC,
            fraud_risk=FraudRiskLevel.LOW,
            fraud_score=0.1,
            fraud_signals=[],
            eligible_amount_eur=1550.0,
            citations=citations,
            confidence=0.9,
            needs_human_review=False,
            explanation="Décision de test.",
        )


def test_sample_claim_runs_end_to_end_parallel_with_real_specialists() -> None:
    claim = load_claim_file(SAMPLE_CLAIM_PATH)
    orchestrator = VeriClaimOrchestrator()

    result = asyncio.run(orchestrator.run(claim))

    assert result.status == "completed"
    assert result.error_codes == []
    assert result.evidence_store is not None
    ids = result.evidence_store.evidence_ids()
    assert "ev-form-incident-date" in ids
    assert "ev-pdf-estimate-amount" in ids
    assert "ev-image-left-side-damage" in ids

    # Vérifie que la télémétrie enregistre latence et statut de chaque étape
    metrics = compute_agent_metrics(result.telemetry)
    assert {"input_validator", "domain_classifier", "form_agent", "doc_agent", "image_agent"}.issubset(
        metrics.keys()
    )
    assert all(m.failure_rate == 0.0 for m in metrics.values())
    assert all(m.avg_latency_ms >= 0.0 for m in metrics.values())


def test_invalid_input_and_out_of_domain_fail_fast_before_specialists() -> None:
    # 1. Description manquante -> invalid_input
    bad_claim = ClaimInput(
        claim_id="CLM-BAD-001",
        policy_id="POL-001",
        incident_date="bad-date",
        incident_description="",
    )
    val = validate_claim_input(bad_claim)
    assert val.is_valid is False
    assert PipelineErrorCode.INVALID_INPUT in val.error_codes

    res_bad = asyncio.run(VeriClaimOrchestrator(specialists=[_CrashingSpecialist()]).run(bad_claim))
    assert res_bad.status == "failed"
    assert PipelineErrorCode.INVALID_INPUT in res_bad.error_codes
    # Le spécialiste ne doit JAMAIS avoir été appelé
    assert all(t.agent_name != "crashing_agent" for t in res_bad.telemetry)

    # 2. Domaine hors auto -> invalid_input
    home_claim = ClaimInput(
        claim_id="CLM-HOME-001",
        policy_id="POL-HOME-001",
        domain="habitation",
        incident_date="2026-11-17",
        incident_description="Degat des eaux dans l'appartement.",
    )
    cls_res = classify_claim_domain(home_claim)
    assert cls_res.is_auto_domain is False

    res_home = asyncio.run(VeriClaimOrchestrator(specialists=[_CrashingSpecialist()]).run(home_claim))
    assert res_home.status == "failed"
    assert PipelineErrorCode.INVALID_INPUT in res_home.error_codes
    assert all(t.agent_name != "crashing_agent" for t in res_home.telemetry)


def test_parallel_fault_isolation_retries_and_metrics() -> None:
    claim = load_claim_file(SAMPLE_CLAIM_PATH)
    flaky = _FlakySpecialist()
    orchestrator = VeriClaimOrchestrator(
        specialists=[
            _SlowSpecialist("slow_1", "ev-form-slow-1", delay=0.02),
            flaky,
            _CrashingSpecialist(),
        ],
        max_retries=1,
    )

    result = asyncio.run(orchestrator.run(claim))

    # L'agent qui crashe n'empêche pas les autres de produire leurs preuves
    assert result.evidence_store is not None
    assert "ev-form-slow-1" in result.evidence_store.evidence_ids()
    assert "ev-form-recovered" in result.evidence_store.evidence_ids()
    assert flaky.calls == 2

    # L'échec isolé déclenche extraction_failed et needs_human_review
    assert PipelineErrorCode.EXTRACTION_FAILED in result.error_codes
    assert result.status == "needs_human_review"

    metrics = compute_agent_metrics(result.telemetry)
    assert metrics["crashing_agent"].failure_rate == 1.0
    assert metrics["flaky_agent"].retries == 1
    assert metrics["flaky_agent"].failure_rate == 0.0


def test_citation_invalid_retry_and_human_review_escalation() -> None:
    claim = load_claim_file(SAMPLE_CLAIM_PATH)

    # Cas 1 : citation invalide persistante -> citation_invalid + needs_human_review
    arb_fail = _HallucinatingArbiter(recover_on_second_call=False)
    res_fail = asyncio.run(
        VeriClaimOrchestrator(
            specialists=[_SlowSpecialist("form_stub", "ev-form-ok", delay=0.0)],
            arbiter_agent=arb_fail,
            max_citation_retries=1,
        ).run(claim)
    )
    assert arb_fail.calls == 2
    assert PipelineErrorCode.CITATION_INVALID in res_fail.error_codes
    assert PipelineErrorCode.NEEDS_HUMAN_REVIEW in res_fail.error_codes
    assert res_fail.status == "needs_human_review"
    assert res_fail.decision is not None
    assert res_fail.decision.decision == CoverageDecision.UNDETERMINED
    assert res_fail.decision.needs_human_review is True

    # Cas 2 : régénération réussie au 2e essai
    arb_recover = _HallucinatingArbiter(recover_on_second_call=True)
    res_ok = asyncio.run(
        VeriClaimOrchestrator(
            specialists=[_SlowSpecialist("form_stub", "ev-form-ok", delay=0.0)],
            arbiter_agent=arb_recover,
            max_citation_retries=1,
        ).run(claim)
    )
    assert arb_recover.calls == 2
    assert res_ok.decision is not None
    assert res_ok.decision.citations == ["ev-form-ok"]
    assert res_ok.decision.regeneration_count == 1


def test_low_quality_attachment_routes_to_human_review(tmp_path: Path) -> None:
    empty_file = tmp_path / "empty.txt"
    empty_file.write_text("", encoding="utf-8")
    claim = ClaimInput(
        claim_id="CLM-LOWQ-001",
        policy_id="POL-001",
        incident_date="2026-11-17",
        incident_description="Choc lateral gauche.",
        attachments=[
            Attachment(
                raw_path="empty.txt",
                resolved_path=empty_file,
                file_type=AttachmentType.TEXT,
                exists=True,
                is_readable=False,
                size_bytes=0,
            )
        ],
    )
    res = asyncio.run(VeriClaimOrchestrator().run(claim))
    assert PipelineErrorCode.LOW_QUALITY in res.error_codes
    assert res.status == "needs_human_review"