"""Validateur de citations 3 niveaux anti-hallucination (Responsable : Youssef — Carte 9).

Niveaux de contrôle :
1. Existence : chaque `ev-*` doit exister dans l'EvidenceStore et chaque `C-*` dans les clauses.
2. Cohérence sémantique : les clauses/preuves citées doivent concorder avec la décision.
3. Rejet explicite (`citation_invalid`) : décide `accept`, `regenerate` ou `escalate_hitl`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.schemas.claim import ContractClause
from vericlaim.schemas.decision import CoverageDecision, DecisionOutput, DecisionRoute
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceStore


class CitationValidationResult(BaseModel):
    """Résultat détaillé de la validation anti-hallucination 3 niveaux."""

    model_config = ConfigDict(extra="forbid")

    is_valid: bool
    error_code: PipelineErrorCode | None = None
    invalid_citations: list[str] = Field(default_factory=list)
    semantic_issues: list[str] = Field(default_factory=list)
    action: Literal["accept", "regenerate", "escalate_hitl"] = "accept"


def validate_citations(
    decision: DecisionOutput,
    evidence_store: EvidenceStore,
    clauses: list[ContractClause],
    *,
    attempt: int = 1,
    max_attempts: int = 2,
) -> CitationValidationResult:
    """Exécute la validation 3 niveaux sur une `DecisionOutput`."""
    valid_evidence_ids = evidence_store.evidence_ids()
    valid_clause_ids = {clause.clause_id.upper() for clause in clauses}

    invalid_citations: list[str] = []
    semantic_issues: list[str] = []

    # ------------------------------------------------------------------
    # Niveau 1 : Existence stricte dans l'EvidenceStore et le contrat
    # ------------------------------------------------------------------
    for raw_cit in decision.citations:
        cit = raw_cit.strip()
        if not cit:
            invalid_citations.append(raw_cit)
            continue
        if cit.startswith("ev-"):
            if cit not in valid_evidence_ids:
                invalid_citations.append(cit)
        elif cit.upper().startswith("C-"):
            if valid_clause_ids and cit.upper() not in valid_clause_ids:
                invalid_citations.append(cit)
        else:
            invalid_citations.append(cit)

    # ------------------------------------------------------------------
    # Niveau 2 : Cohérence sémantique citations <-> décision / routage
    # ------------------------------------------------------------------
    cited_clauses = {c.upper() for c in decision.citations if c.upper().startswith("C-")}

    if not decision.citations:
        semantic_issues.append("Aucune citation fournie pour justifier la decision.")

    if decision.decision == CoverageDecision.COVERED:
        if "C-02" in cited_clauses:
            semantic_issues.append(
                "Incoherence semantique : la clause d'exclusion C-02 ne peut pas justifier 'covered'."
            )
        if valid_clause_ids and "C-01" in valid_clause_ids and "C-01" not in cited_clauses:
            semantic_issues.append(
                "Incoherence semantique : une decision 'covered' doit citer la clause de garantie C-01."
            )

    if (
        decision.decision == CoverageDecision.NOT_COVERED
        and "C-05" in cited_clauses
        and "C-02" not in cited_clauses
        and "C-01" not in cited_clauses
    ):
            semantic_issues.append(
                "Incoherence semantique : C-05 (franchise) seule ne justifie pas un refus 'not_covered'."
            )

    if (
        decision.route == DecisionRoute.FRAUD_REVIEW
        and valid_clause_ids
        and "C-04" in valid_clause_ids
        and "C-04" not in cited_clauses
    ):
            semantic_issues.append(
                "Incoherence semantique : un routage 'fraud_review' doit citer la clause C-04."
            )

    # ------------------------------------------------------------------
    # Niveau 3 : Rejet explicite `citation_invalid` + action déterministe
    # ------------------------------------------------------------------
    if invalid_citations or semantic_issues:
        action: Literal["accept", "regenerate", "escalate_hitl"] = (
            "regenerate" if attempt < max_attempts else "escalate_hitl"
        )
        return CitationValidationResult(
            is_valid=False,
            error_code=PipelineErrorCode.CITATION_INVALID,
            invalid_citations=invalid_citations,
            semantic_issues=semantic_issues,
            action=action,
        )

    return CitationValidationResult(
        is_valid=True,
        error_code=None,
        invalid_citations=[],
        semantic_issues=[],
        action="accept",
    )