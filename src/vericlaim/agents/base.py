"""Interfaces gelées des agents VeriClaim pour le développement parallèle (Carte 2)."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.schemas.claim import ClaimInput, ContractClause, PolicyInput
from vericlaim.schemas.decision import DecisionOutput, FraudRiskLevel, LetterDraft
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import (
    ConsistencyAssessment,
    EvidenceItem,
    EvidenceStore,
    FraudAssessment,
)


class ExtractionOutput(BaseModel):
    """Sortie standardisée d'un agent spécialiste (Form, Doc, Image, Audio)."""

    model_config = ConfigDict(extra="forbid")

    evidences: list[EvidenceItem] = Field(default_factory=list)
    error_codes: list[PipelineErrorCode] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ContractReasoningOutput(BaseModel):
    """Sortie structurée du raisonneur contrat (RAG clauses C-01..C-05)."""

    model_config = ConfigDict(extra="forbid")

    evidences: list[EvidenceItem] = Field(default_factory=list)
    applicable_clauses: list[str] = Field(default_factory=list)
    coverage_applicable: bool | None = None
    deductible_eur: float | None = Field(default=None, ge=0.0)


class ConsistencyOutput(BaseModel):
    """Sortie structurée de l'auditeur de cohérence multi-modale."""

    model_config = ConfigDict(extra="forbid")

    consistency: ConsistencyAssessment
    missing_modalities: list[str] = Field(default_factory=list)


class FraudOutput(BaseModel):
    """Sortie structurée de l'agrégateur de risque de fraude."""

    model_config = ConfigDict(extra="forbid")

    fraud: FraudAssessment
    fraud_risk: FraudRiskLevel


class SpecialistAgent(Protocol):
    """Agent d'extraction lisant les pièces brutes et produisant des preuves typées."""

    name: str

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        """Extrait des `EvidenceItem` conformes à `contracts/evidence-store.schema.json`."""


class ContractReasoningAgent(Protocol):
    """Agent de raisonnement contrat opérant sur l'EvidenceStore, la police et les clauses."""

    name: str

    async def analyze(
        self,
        evidence_store: EvidenceStore,
        policy: PolicyInput | None,
        clauses: list[ContractClause],
    ) -> ContractReasoningOutput:
        """Identifie les clauses applicables et produit des preuves contractuelles."""


ReasoningAgent = ContractReasoningAgent


class ConsistencyAgent(Protocol):
    """Auditeur de cohérence multi-modale opérant uniquement sur l'EvidenceStore."""

    name: str

    async def audit(self, evidence_store: EvidenceStore) -> ConsistencyOutput:
        """Détecte pièces manquantes (`ambiguous`) et contradictions (`inconsistent`)."""


class FraudAgent(Protocol):
    """Agrégateur de signaux de fraude explicables (signal != preuve)."""

    name: str

    async def score(self, evidence_store: EvidenceStore) -> FraudOutput:
        """Calcule un score [0..1] et des signaux citant des `evidence_id`."""


class BlindArbiterAgent(Protocol):
    """Arbitre aveugle : reçoit UNIQUEMENT l'EvidenceStore validé, jamais les pièces brutes."""

    name: str

    async def adjudicate(
        self,
        evidence_store: EvidenceStore,
        clauses: list[ContractClause],
    ) -> DecisionOutput:
        """Produit une décision structurée avec citations vérifiables."""


class LetterAgent(Protocol):
    """Rédacteur de lettre de sortie basée uniquement sur la décision et l'EvidenceStore."""

    name: str

    async def draft(
        self,
        decision: DecisionOutput,
        evidence_store: EvidenceStore,
    ) -> LetterDraft:
        """Rédige un projet de lettre de règlement, refus ou demande de pièces."""
