"""Coordinateur déterministe statique `asyncio` (Responsable : Youssef — Carte 6).

Règle d'architecture non négociable :
- Étapes, retries et états d'erreur sont décidés par du code statique, jamais par un LLM.
- Les spécialistes (Form, Doc, Image) tournent en parallèle avec isolation des pannes
  et écrivent dans l'EvidenceStore.
- L'arbitre ne reçoit QUE l'EvidenceStore validé, jamais les pièces brutes.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.agents.base import (
    BlindArbiterAgent,
    ConsistencyAgent,
    ContractReasoningAgent,
    ExtractionOutput,
    FraudAgent,
    LetterAgent,
    SpecialistAgent,
)
from vericlaim.agents.doc_agent import DocAgent
from vericlaim.agents.form_agent import FormAgent
from vericlaim.agents.image_agent import ImageAgent
from vericlaim.ingestion.classifier import classify_claim_domain
from vericlaim.ingestion.validator import validate_claim_input
from vericlaim.schemas.claim import ClaimInput, ContractClause, PolicyInput
from vericlaim.schemas.decision import (
    CoverageDecision,
    DecisionOutput,
    DecisionRoute,
    FraudRiskLevel,
    PipelineResult,
)
from vericlaim.schemas.errors import AgentTelemetry, PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceItem, EvidenceStore
from vericlaim.validators.schema_validator import validate_evidence_store

T = TypeVar("T")


class AgentRuntimeMetrics(BaseModel):
    """Agrégat de latence (ms) et de taux d'échec par agent."""

    model_config = ConfigDict(extra="forbid")

    agent_name: str
    calls: int = Field(..., ge=0)
    failures: int = Field(..., ge=0)
    retries: int = Field(..., ge=0)
    failure_rate: float = Field(..., ge=0.0, le=1.0)
    avg_latency_ms: float = Field(..., ge=0.0)
    max_latency_ms: float = Field(..., ge=0.0)


def compute_agent_metrics(telemetry: list[AgentTelemetry]) -> dict[str, AgentRuntimeMetrics]:
    """Calcule automatiquement la latence (ms) et le taux d'échec par agent."""
    grouped: dict[str, list[AgentTelemetry]] = {}
    for entry in telemetry:
        grouped.setdefault(entry.agent_name, []).append(entry)

    metrics: dict[str, AgentRuntimeMetrics] = {}
    for agent_name, entries in grouped.items():
        calls = len(entries)
        failures = sum(1 for e in entries if e.status == "failed")
        retries = sum(1 for e in entries if e.status == "retried")
        latencies = [e.latency_ms for e in entries]
        metrics[agent_name] = AgentRuntimeMetrics(
            agent_name=agent_name,
            calls=calls,
            failures=failures,
            retries=retries,
            failure_rate=round(failures / calls, 4) if calls else 0.0,
            avg_latency_ms=round(sum(latencies) / calls, 3) if calls else 0.0,
            max_latency_ms=round(max(latencies), 3) if calls else 0.0,
        )
    return metrics


def _append_unique(target: list[PipelineErrorCode], codes: list[PipelineErrorCode]) -> None:
    for code in codes:
        if code not in target:
            target.append(code)


def _merge_evidences(existing: list[EvidenceItem], incoming: list[EvidenceItem]) -> list[EvidenceItem]:
    """Fusionne les preuves en garantissant l'unicité stricte des `evidence_id`."""
    merged = list(existing)
    used_ids = {item.evidence_id for item in merged}

    for item in incoming:
        if item.evidence_id not in used_ids:
            merged.append(item)
            used_ids.add(item.evidence_id)
            continue

        # Suffixe déterministe si deux agents produisent accidentellement le même ID
        counter = 2
        candidate = f"{item.evidence_id}-{counter}"
        while candidate in used_ids:
            counter += 1
            candidate = f"{item.evidence_id}-{counter}"
        merged.append(item.model_copy(update={"evidence_id": candidate}))
        used_ids.add(candidate)

    return merged


def _check_decision_citations(
    decision: DecisionOutput,
    evidence_store: EvidenceStore,
    clauses: list[ContractClause],
) -> list[str]:
    """Vérifie que chaque citation (`ev-*` ou clause) existe dans l'EvidenceStore ou le contrat."""
    valid_ev_ids = evidence_store.evidence_ids()
    valid_clause_ids = {clause.clause_id for clause in clauses}
    invalid: list[str] = []

    for citation in decision.citations:
        if citation.startswith("ev-"):
            if citation not in valid_ev_ids:
                invalid.append(citation)
        elif valid_clause_ids and citation not in valid_clause_ids:
            invalid.append(citation)
        elif not valid_clause_ids and not citation.startswith("C-"):
            invalid.append(citation)

    return invalid


class VeriClaimOrchestrator:
    """Graphe d'orchestration statique et 100 % déterministe (aucun routage par LLM)."""

    def __init__(
        self,
        *,
        specialists: list[SpecialistAgent] | None = None,
        contract_agent: ContractReasoningAgent | None = None,
        consistency_agent: ConsistencyAgent | None = None,
        fraud_agent: FraudAgent | None = None,
        arbiter_agent: BlindArbiterAgent | None = None,
        letter_agent: LetterAgent | None = None,
        max_retries: int = 1,
        max_citation_retries: int = 1,
        retry_backoff_seconds: float = 0.0,
    ) -> None:
        self.specialists: list[SpecialistAgent] = (
            list(specialists)
            if specialists is not None
            else [FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)]
        )
        self.contract_agent = contract_agent
        self.consistency_agent = consistency_agent
        self.fraud_agent = fraud_agent
        self.arbiter_agent = arbiter_agent
        self.letter_agent = letter_agent
        self.max_retries = max(0, max_retries)
        self.max_citation_retries = max(0, max_citation_retries)
        self.retry_backoff_seconds = max(0.0, retry_backoff_seconds)

    async def _run_with_telemetry(
        self,
        agent_name: str,
        fn: Callable[[], Awaitable[T]],
        *,
        error_code_on_failure: PipelineErrorCode,
        allow_retry: bool = True,
    ) -> tuple[T | None, AgentTelemetry]:
        """Exécute une étape avec retries déterministes et chronométrage en millisecondes."""
        attempts = 1 + (self.max_retries if allow_retry else 0)
        start = time.perf_counter()
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                result = await fn()
                latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
                status = "retried" if attempt > 1 else "ok"
                return result, AgentTelemetry(
                    agent_name=agent_name,
                    status=status,
                    latency_ms=latency_ms,
                    metadata={"attempts": attempt},
                )
            except Exception as exc:
                last_exc = exc
                if attempt < attempts and self.retry_backoff_seconds > 0:
                    await asyncio.sleep(self.retry_backoff_seconds)

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        return None, AgentTelemetry(
            agent_name=agent_name,
            status="failed",
            latency_ms=latency_ms,
            error_code=error_code_on_failure,
            metadata={"attempts": attempts, "error": str(last_exc) if last_exc else "unknown"},
        )

    async def run(
        self,
        claim: ClaimInput,
        *,
        policy: PolicyInput | None = None,
        clauses: list[ContractClause] | None = None,
    ) -> PipelineResult:
        """Exécute le graphe statique complet d'un dossier de sinistre automobile."""
        telemetry: list[AgentTelemetry] = []
        error_codes: list[PipelineErrorCode] = []
        effective_policy = policy or claim.policy
        effective_clauses = list(clauses or [])

        # ------------------------------------------------------------------
        # ÉTAPE 1 : Validation entrante déterministe (avant tout spécialiste)
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        validation = validate_claim_input(claim)
        val_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        _append_unique(error_codes, validation.error_codes)

        if not validation.is_valid:
            telemetry.append(
                AgentTelemetry(
                    agent_name="input_validator",
                    status="failed",
                    latency_ms=val_ms,
                    error_code=PipelineErrorCode.INVALID_INPUT,
                    metadata={"reasons": validation.reasons},
                )
            )
            return PipelineResult(
                claim_id=claim.claim_id,
                status="failed",
                evidence_store=None,
                decision=None,
                error_codes=error_codes,
                telemetry=telemetry,
            )

        telemetry.append(
            AgentTelemetry(
                agent_name="input_validator",
                status="ok",
                latency_ms=val_ms,
                error_code=validation.error_codes[0] if validation.error_codes else None,
                metadata={"warnings": validation.reasons},
            )
        )

        # ------------------------------------------------------------------
        # ÉTAPE 2 : Classification domaine auto (statique)
        # ------------------------------------------------------------------
        t1 = time.perf_counter()
        domain_cls = classify_claim_domain(claim)
        cls_ms = round((time.perf_counter() - t1) * 1000.0, 3)

        if not domain_cls.is_auto_domain:
            _append_unique(error_codes, [PipelineErrorCode.INVALID_INPUT])
            telemetry.append(
                AgentTelemetry(
                    agent_name="domain_classifier",
                    status="failed",
                    latency_ms=cls_ms,
                    error_code=PipelineErrorCode.INVALID_INPUT,
                    metadata={"detected_domain": domain_cls.domain, "reason": domain_cls.reason},
                )
            )
            return PipelineResult(
                claim_id=claim.claim_id,
                status="failed",
                evidence_store=None,
                decision=None,
                error_codes=error_codes,
                telemetry=telemetry,
            )

        telemetry.append(
            AgentTelemetry(
                agent_name="domain_classifier",
                status="ok",
                latency_ms=cls_ms,
                metadata={
                    "domain": domain_cls.domain,
                    "confidence": domain_cls.confidence,
                    "modalities": domain_cls.modality_counts,
                },
            )
        )

        # ------------------------------------------------------------------
        # ÉTAPE 3 : Extraction parallèle asynchrone avec isolation des pannes
        # ------------------------------------------------------------------
        async def _run_specialist(
            agent: SpecialistAgent,
        ) -> tuple[ExtractionOutput | None, AgentTelemetry]:
            return await self._run_with_telemetry(
                agent.name,
                lambda a=agent: a.extract(claim),
                error_code_on_failure=PipelineErrorCode.EXTRACTION_FAILED,
                allow_retry=True,
            )

        specialist_results = await asyncio.gather(
            *(_run_specialist(agent) for agent in self.specialists),
            return_exceptions=True,
        )

        evidences: list[EvidenceItem] = []
        for idx, res in enumerate(specialist_results):
            agent_name = self.specialists[idx].name
            if isinstance(res, BaseException):
                _append_unique(error_codes, [PipelineErrorCode.EXTRACTION_FAILED])
                telemetry.append(
                    AgentTelemetry(
                        agent_name=agent_name,
                        status="failed",
                        latency_ms=0.0,
                        error_code=PipelineErrorCode.EXTRACTION_FAILED,
                        metadata={"error": str(res)},
                    )
                )
                continue

            extraction, agent_tel = res
            if extraction is None:
                _append_unique(error_codes, [PipelineErrorCode.EXTRACTION_FAILED])
                telemetry.append(agent_tel)
                continue

            if extraction.error_codes:
                _append_unique(error_codes, extraction.error_codes)
                # Marque le premier code d'erreur métier sur la télémétrie sans crasher le pipeline
                agent_tel = agent_tel.model_copy(
                    update={
                        "error_code": extraction.error_codes[0],
                        "metadata": {
                            **agent_tel.metadata,
                            "evidences_count": len(extraction.evidences),
                            "warnings": extraction.warnings,
                        },
                    }
                )
            else:
                agent_tel = agent_tel.model_copy(
                    update={
                        "metadata": {
                            **agent_tel.metadata,
                            "evidences_count": len(extraction.evidences),
                        }
                    }
                )
            telemetry.append(agent_tel)
            evidences = _merge_evidences(evidences, extraction.evidences)

        # ------------------------------------------------------------------
        # ÉTAPE 4 : Construction & validation stricte de l'EvidenceStore
        # ------------------------------------------------------------------
        t_val = time.perf_counter()
        raw_store = EvidenceStore(claim_id=claim.claim_id, domain="auto", evidences=evidences)
        schema_check = validate_evidence_store(raw_store)
        schema_ms = round((time.perf_counter() - t_val) * 1000.0, 3)

        if not schema_check.is_valid or schema_check.evidence_store is None:
            _append_unique(
                error_codes,
                [PipelineErrorCode.EXTRACTION_FAILED, PipelineErrorCode.NEEDS_HUMAN_REVIEW],
            )
            telemetry.append(
                AgentTelemetry(
                    agent_name="evidence_store_validator",
                    status="failed",
                    latency_ms=schema_ms,
                    error_code=PipelineErrorCode.EXTRACTION_FAILED,
                    metadata={"errors": schema_check.errors},
                )
            )
            return PipelineResult(
                claim_id=claim.claim_id,
                status="needs_human_review",
                evidence_store=None,
                decision=None,
                error_codes=error_codes,
                telemetry=telemetry,
            )

        evidence_store = schema_check.evidence_store
        telemetry.append(
            AgentTelemetry(
                agent_name="evidence_store_validator",
                status="ok",
                latency_ms=schema_ms,
                metadata={"evidences_count": len(evidence_store.evidences)},
            )
        )

        # ------------------------------------------------------------------
        # ÉTAPE 5 : Raisonnement contrat (RAG)
        # ------------------------------------------------------------------
        if self.contract_agent is not None:
            contract_out, contract_tel = await self._run_with_telemetry(
                self.contract_agent.name,
                lambda: self.contract_agent.analyze(  # type: ignore[union-attr]
                    evidence_store, effective_policy, effective_clauses
                ),
                error_code_on_failure=PipelineErrorCode.NEEDS_HUMAN_REVIEW,
                allow_retry=True,
            )
            telemetry.append(contract_tel)
            if contract_out is None:
                _append_unique(error_codes, [PipelineErrorCode.NEEDS_HUMAN_REVIEW])
            elif contract_out.evidences:
                merged = _merge_evidences(evidence_store.evidences, contract_out.evidences)
                evidence_store = evidence_store.model_copy(update={"evidences": merged})

        # ------------------------------------------------------------------
        # ÉTAPE 6 : Audit de cohérence multi-modale
        # ------------------------------------------------------------------
        if self.consistency_agent is not None:
            consistency_out, cons_tel = await self._run_with_telemetry(
                self.consistency_agent.name,
                lambda: self.consistency_agent.audit(evidence_store),  # type: ignore[union-attr]
                error_code_on_failure=PipelineErrorCode.NEEDS_HUMAN_REVIEW,
                allow_retry=True,
            )
            telemetry.append(cons_tel)
            if consistency_out is None:
                _append_unique(error_codes, [PipelineErrorCode.NEEDS_HUMAN_REVIEW])
            else:
                evidence_store = evidence_store.model_copy(
                    update={"consistency": consistency_out.consistency}
                )

        # ------------------------------------------------------------------
        # ÉTAPE 7 : Agrégation du risque de fraude
        # ------------------------------------------------------------------
        if self.fraud_agent is not None:
            fraud_out, fraud_tel = await self._run_with_telemetry(
                self.fraud_agent.name,
                lambda: self.fraud_agent.score(evidence_store),  # type: ignore[union-attr]
                error_code_on_failure=PipelineErrorCode.NEEDS_HUMAN_REVIEW,
                allow_retry=True,
            )
            telemetry.append(fraud_tel)
            if fraud_out is None:
                _append_unique(error_codes, [PipelineErrorCode.NEEDS_HUMAN_REVIEW])
            else:
                evidence_store = evidence_store.model_copy(update={"fraud": fraud_out.fraud})

        # Revalidation finale avant passage de la frontière EvidenceStore -> Arbitre aveugle
        final_store_check = validate_evidence_store(evidence_store)
        if final_store_check.is_valid and final_store_check.evidence_store is not None:
            evidence_store = final_store_check.evidence_store

        # ------------------------------------------------------------------
        # ÉTAPE 8 : Arbitre aveugle (UNIQUEMENT EvidenceStore) + contrôle citations
        # ------------------------------------------------------------------
        decision: DecisionOutput | None = None
        if self.arbiter_agent is not None:
            # Copie isolée : aucune référence au ClaimInput ni aux pièces brutes ne passe
            isolated_store = EvidenceStore.model_validate(evidence_store.to_contract_dict())
            citation_attempts = 1 + self.max_citation_retries
            regen_count = 0

            for attempt in range(1, citation_attempts + 1):
                candidate, arb_tel = await self._run_with_telemetry(
                    self.arbiter_agent.name,
                    lambda s=isolated_store: self.arbiter_agent.adjudicate(  # type: ignore[union-attr]
                        s, effective_clauses
                    ),
                    error_code_on_failure=PipelineErrorCode.NEEDS_HUMAN_REVIEW,
                    allow_retry=False,
                )

                if candidate is None:
                    telemetry.append(arb_tel)
                    _append_unique(error_codes, [PipelineErrorCode.NEEDS_HUMAN_REVIEW])
                    break

                invalid_citations = _check_decision_citations(
                    candidate, isolated_store, effective_clauses
                )
                if not invalid_citations:
                    if regen_count > 0:
                        candidate = candidate.model_copy(
                            update={"regeneration_count": regen_count}
                        )
                    telemetry.append(arb_tel)
                    decision = candidate
                    _append_unique(error_codes, decision.error_codes)
                    break

                # Citation invalide détectée -> retry contrôlé puis escalade HITL
                _append_unique(error_codes, [PipelineErrorCode.CITATION_INVALID])
                telemetry.append(
                    arb_tel.model_copy(
                        update={
                            "status": "retried" if attempt < citation_attempts else "fallback",
                            "error_code": PipelineErrorCode.CITATION_INVALID,
                            "metadata": {
                                **arb_tel.metadata,
                                "invalid_citations": invalid_citations,
                            },
                        }
                    )
                )
                if attempt < citation_attempts:
                    regen_count += 1
                    continue

                # Échec persistant des citations -> escalade obligatoire vers revue humaine
                _append_unique(error_codes, [PipelineErrorCode.NEEDS_HUMAN_REVIEW])
                decision = DecisionOutput(
                    claim_id=claim.claim_id,
                    decision=CoverageDecision.UNDETERMINED,
                    route=DecisionRoute.HUMAN_REVIEW,
                    fraud_risk=FraudRiskLevel.UNKNOWN,
                    fraud_score=isolated_store.fraud.score,
                    fraud_signals=list(isolated_store.fraud.signals),
                    eligible_amount_eur=None,
                    citations=[],
                    confidence=0.0,
                    needs_human_review=True,
                    explanation=(
                        "Escalade automatique vers revue humaine : citations invalides détectées "
                        f"({', '.join(invalid_citations)})."
                    ),
                    error_codes=list(error_codes),
                    regeneration_count=regen_count,
                )

        # ------------------------------------------------------------------
        # ÉTAPE 9 : Rédaction de lettre de sortie (si arbitre + letter_agent)
        # ------------------------------------------------------------------
        if decision is not None and self.letter_agent is not None:
            isolated_store = EvidenceStore.model_validate(evidence_store.to_contract_dict())
            letter, letter_tel = await self._run_with_telemetry(
                self.letter_agent.name,
                lambda d=decision, s=isolated_store: self.letter_agent.draft(d, s),  # type: ignore[union-attr]
                error_code_on_failure=PipelineErrorCode.NEEDS_HUMAN_REVIEW,
                allow_retry=True,
            )
            telemetry.append(letter_tel)
            if letter is not None:
                decision = decision.model_copy(update={"letter_draft": letter})

        # ------------------------------------------------------------------
        # ÉTAPE 10 : Statut final déterministe
        # ------------------------------------------------------------------
        needs_review = (
            PipelineErrorCode.NEEDS_HUMAN_REVIEW in error_codes
            or PipelineErrorCode.CITATION_INVALID in error_codes
            or PipelineErrorCode.LOW_QUALITY in error_codes
            or PipelineErrorCode.EXTRACTION_FAILED in error_codes
            or (decision is not None and decision.needs_human_review)
        )

        if decision is not None and error_codes:
            merged_decision_errors = list(decision.error_codes)
            _append_unique(merged_decision_errors, error_codes)
            decision = decision.model_copy(
                update={
                    "error_codes": merged_decision_errors,
                    "needs_human_review": decision.needs_human_review or needs_review,
                }
            )

        final_status: str = "needs_human_review" if needs_review else "completed"
        return PipelineResult(
            claim_id=claim.claim_id,
            status=final_status,  # type: ignore[arg-type]
            evidence_store=evidence_store,
            decision=decision,
            error_codes=error_codes,
            telemetry=telemetry,
        )