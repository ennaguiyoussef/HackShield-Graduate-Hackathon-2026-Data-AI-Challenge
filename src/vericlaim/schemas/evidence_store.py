"""Modèles Pydantic v2 de l'EvidenceStore (Responsable : Youssef — Carte 2).

Alignement strict sur `contracts/evidence-store.schema.json`.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EVIDENCE_ID_PATTERN = r"^ev-[a-z0-9-]+$"


class SourceType(StrEnum):
    """Modalités autorisées dans `contracts/evidence-store.schema.json`."""

    FORM = "form"
    IMAGE = "image"
    PDF = "pdf"
    AUDIO = "audio"
    CONTRACT = "contract"


class ConsistencyStatus(StrEnum):
    """Statuts de cohérence multi-modale autorisés."""

    CONSISTENT = "consistent"
    AMBIGUOUS = "ambiguous"
    INCONSISTENT = "inconsistent"


class EvidenceItem(BaseModel):
    """Preuve structurée produite par un agent spécialiste ou contractuel."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(..., pattern=EVIDENCE_ID_PATTERN)
    source_type: SourceType
    source_ref: str | None = Field(default=None, min_length=1)
    claim: str = Field(..., min_length=1)
    confidence: float = Field(..., ge=0.0, le=1.0)
    attributes: dict[str, Any] | None = None


class FraudAssessment(BaseModel):
    """Score et signaux explicables produits par l'agrégateur de fraude."""

    model_config = ConfigDict(extra="forbid")

    score: float = Field(default=0.0, ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list)


class ConsistencyAssessment(BaseModel):
    """Conclusion de l'auditeur de cohérence multi-modale."""

    model_config = ConfigDict(extra="forbid")

    status: ConsistencyStatus = ConsistencyStatus.CONSISTENT
    issues: list[str] = Field(default_factory=list)


class EvidenceStore(BaseModel):
    """Frontière typée stricte entre les spécialistes et l'arbitre aveugle."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., min_length=1)
    domain: Literal["auto"] = "auto"
    evidences: list[EvidenceItem] = Field(default_factory=list)
    fraud: FraudAssessment = Field(default_factory=FraudAssessment)
    consistency: ConsistencyAssessment = Field(default_factory=ConsistencyAssessment)

    @model_validator(mode="after")
    def _ensure_unique_evidence_ids(self) -> EvidenceStore:
        seen: set[str] = set()
        duplicates: list[str] = []
        for item in self.evidences:
            if item.evidence_id in seen:
                duplicates.append(item.evidence_id)
            seen.add(item.evidence_id)
        if duplicates:
            dup_list = ", ".join(sorted(set(duplicates)))
            raise ValueError(f"Duplicate evidence_id values are not allowed: {dup_list}")
        return self

    def evidence_ids(self) -> set[str]:
        """Retourne l'ensemble des `evidence_id` présents dans ce store."""
        return {item.evidence_id for item in self.evidences}

    def get_evidence(self, evidence_id: str) -> EvidenceItem | None:
        """Recherche une preuve par son `evidence_id`."""
        for item in self.evidences:
            if item.evidence_id == evidence_id:
                return item
        return None

    def by_source_type(self, source_type: SourceType) -> list[EvidenceItem]:
        """Filtre les preuves par type de source."""
        return [item for item in self.evidences if item.source_type == source_type]

    def to_contract_dict(self) -> dict[str, Any]:
        """Sérialise en dictionnaire compatible JSON Schema (omet les clés None)."""
        return self.model_dump(mode="json", exclude_none=True)
