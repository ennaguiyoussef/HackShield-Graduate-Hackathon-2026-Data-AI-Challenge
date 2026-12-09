"""États d'erreur minimaux obligatoires, anomalies d'ingestion et télémétrie (ARCHITECTURE.md)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PipelineErrorCode(StrEnum):
    """Les 5 états d'erreur obligatoires du graphe déterministe VeriClaim."""

    INVALID_INPUT = "invalid_input"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    CITATION_INVALID = "citation_invalid"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


class IngestionIssueCode(StrEnum):
    """Codes d'anomalie détectés lors du chargement et du contrôle d'un dossier."""

    MISSING_FILE = "missing_file"
    UNREADABLE_FILE = "unreadable_file"
    UNSUPPORTED_ATTACHMENT = "unsupported_attachment"
    INVALID_CLAIM_FORMAT = "invalid_claim_format"

    def to_pipeline_error(self) -> PipelineErrorCode:
        """Associe chaque anomalie d'ingestion à l'état d'erreur officiel du pipeline."""
        if self == IngestionIssueCode.UNREADABLE_FILE:
            return PipelineErrorCode.LOW_QUALITY
        if self == IngestionIssueCode.MISSING_FILE:
            return PipelineErrorCode.NEEDS_HUMAN_REVIEW
        return PipelineErrorCode.INVALID_INPUT


class IngestionIssue(BaseModel):
    """Anomalie structurée remontée par le module d'ingestion."""

    model_config = ConfigDict(extra="forbid")

    code: IngestionIssueCode
    file_path: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)


class AgentTelemetry(BaseModel):
    """Mesure standardisée de latence, statut et coût par étape d'agent."""

    model_config = ConfigDict(extra="forbid")

    agent_name: str = Field(..., min_length=1)
    status: Literal["ok", "retried", "failed", "fallback"]
    latency_ms: float = Field(..., ge=0.0)
    error_code: PipelineErrorCode | None = None
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
