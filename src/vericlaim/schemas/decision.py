"""Modèles Pydantic v2 de décision, revue humaine et résultat de pipeline (Youssef — Carte 2)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.schemas.errors import AgentTelemetry, PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceStore


class CoverageDecision(StrEnum):
    """Décisions d'arbitrage possibles."""

    COVERED = "covered"
    NOT_COVERED = "not_covered"
    UNDETERMINED = "undetermined"


class DecisionRoute(StrEnum):
    """Routage du dossier en sortie d'arbitrage."""

    AUTOMATIC = "automatic"
    HUMAN_REVIEW = "human_review"
    FRAUD_REVIEW = "fraud_review"


class FraudRiskLevel(StrEnum):
    """Niveau qualitatif de risque de fraude."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class LetterDraft(BaseModel):
    """Projet de lettre produit à partir de la décision validée."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., min_length=1)
    subject: str = Field(..., min_length=1)
    body: str = Field(..., min_length=1)
    tone: Literal["approval", "decline", "request_documents", "under_review"]
    citations: list[str] = Field(default_factory=list)


class DecisionOutput(BaseModel):
    """Sortie structurée de l'arbitre alignée sur `results/example-decision.json`."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., min_length=1)
    decision: CoverageDecision
    route: DecisionRoute
    fraud_risk: FraudRiskLevel = FraudRiskLevel.LOW
    fraud_score: float = Field(..., ge=0.0, le=1.0)
    fraud_signals: list[str] = Field(default_factory=list)
    eligible_amount_eur: float | None = Field(default=None, ge=0.0)
    citations: list[str] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    needs_human_review: bool
    explanation: str = Field(..., min_length=1)
    error_codes: list[PipelineErrorCode] = Field(default_factory=list)
    regeneration_count: int = Field(default=0, ge=0)
    letter_draft: LetterDraft | None = None


class HumanReviewItem(BaseModel):
    """Élément de file pour le portail de revue humaine (HITL)."""

    model_config = ConfigDict(extra="forbid")

    review_id: str = Field(..., min_length=1)
    claim_id: str = Field(..., min_length=1)
    queue_type: Literal["human_review", "fraud_review"]
    review_status: Literal["pending", "approved", "rejected", "need_more_docs"] = "pending"
    fraud_score: float = Field(..., ge=0.0, le=1.0)
    reason: str = Field(..., min_length=1)
    reviewer_name: str | None = None
    reviewer_comment: str = ""
    final_decision: CoverageDecision | None = None
    final_amount_eur: float | None = Field(default=None, ge=0.0)


class PipelineResult(BaseModel):
    """Résultat global retourné par l'orchestrateur déterministe."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., min_length=1)
    status: Literal["completed", "needs_human_review", "failed"]
    evidence_store: EvidenceStore | None = None
    decision: DecisionOutput | None = None
    error_codes: list[PipelineErrorCode] = Field(default_factory=list)
    telemetry: list[AgentTelemetry] = Field(default_factory=list)
