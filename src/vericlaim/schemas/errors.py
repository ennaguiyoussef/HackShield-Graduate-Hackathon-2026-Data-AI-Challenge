"""États d'erreur minimaux obligatoires et télémétrie d'exécution (ARCHITECTURE.md)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class PipelineErrorCode(StrEnum):
    """Les 5 états d'erreur obligatoires du graphe déterministe VeriClaim."""

    INVALID_INPUT = "invalid_input"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    CITATION_INVALID = "citation_invalid"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


@dataclass(frozen=True)
class AgentTelemetry:
    """Mesure standardisée de latence, statut et coût par étape d'agent."""

    agent_name: str
    status: str  # "ok" | "retried" | "failed" | "fallback"
    latency_ms: float
    error_code: PipelineErrorCode | None = None
    estimated_cost_usd: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
