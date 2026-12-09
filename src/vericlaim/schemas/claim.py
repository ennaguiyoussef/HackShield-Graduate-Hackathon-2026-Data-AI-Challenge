"""Modèles Pydantic v2 d'entrée dossier, police et clauses contrat (Youssef — Carte 2)."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vericlaim.schemas.errors import IngestionIssue


class AttachmentType(StrEnum):
    """Types de pièces jointes reconnus à l'ingestion."""

    IMAGE = "image"
    PDF = "pdf"
    TEXT = "text"
    AUDIO = "audio"
    UNKNOWN = "unknown"


class Attachment(BaseModel):
    """Référence et état de lisibilité d'une pièce jointe d'un dossier de sinistre."""

    model_config = ConfigDict(extra="forbid")

    raw_path: str = Field(..., min_length=1)
    resolved_path: Path
    file_type: AttachmentType
    exists: bool = False
    is_readable: bool = False
    size_bytes: int = Field(default=0, ge=0)


AttachmentInput = Attachment


class PolicyInput(BaseModel):
    """Police d'assurance associée au dossier (sample-claim ou synthetic-dataset)."""

    model_config = ConfigDict(extra="forbid")

    policy_id: str = Field(..., min_length=1)
    product: str = Field(default="auto-standard", min_length=1)
    effective_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    effective_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    coverage: list[str] = Field(default_factory=list)
    deductible_eur: float = Field(default=0.0, ge=0.0)

    @field_validator("coverage", mode="before")
    @classmethod
    def _normalize_coverage(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            return [stripped] if stripped else []
        if value is None:
            return []
        return [str(item) for item in value]


class ClaimInput(BaseModel):
    """Format unifié d'un dossier entrant (`sample-claim` et `synthetic-dataset`)."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., min_length=1)
    policy_id: str = Field(..., min_length=1)
    domain: str = Field(default="auto", min_length=1)
    incident_date: str = ""
    incident_type: str = Field(default="collision", min_length=1)
    incident_description: str = ""
    incident_location: str | None = None
    declared_at: str | None = None
    estimated_amount_eur: float = Field(default=0.0, ge=0.0)
    policy: PolicyInput | None = None
    attachments: list[Attachment] = Field(default_factory=list)
    issues: list[IngestionIssue] = Field(default_factory=list)
    raw_data: dict[str, Any] = Field(default_factory=dict)
    reported_by: str = Field(default="policyholder", min_length=1)
    contract_path: str | None = None

    @property
    def has_critical_issues(self) -> bool:
        """Indique si des anomalies ont été relevées dès l'ingestion."""
        return len(self.issues) > 0


class ContractClause(BaseModel):
    """Clause contractuelle issue du corpus (`auto-policy-synthetic.md`, `C-01`..`C-05`)."""

    model_config = ConfigDict(extra="forbid")

    clause_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)
    source_ref: str | None = None
