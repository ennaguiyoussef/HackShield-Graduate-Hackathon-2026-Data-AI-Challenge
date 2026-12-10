"""Validation entrante des pièces jointes et des dossiers de sinistre (Carte 6)."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.schemas.claim import Attachment, AttachmentType, ClaimInput
from vericlaim.schemas.errors import IngestionIssue, IngestionIssueCode, PipelineErrorCode

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ClaimValidationResult(BaseModel):
    """Résultat déterministe de la validation entrante d'un dossier."""

    model_config = ConfigDict(extra="forbid")

    is_valid: bool
    error_codes: list[PipelineErrorCode] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


def validate_attachment_file(attachment: Attachment) -> IngestionIssue | None:
    """Vérifie l'existence et la lisibilité d'une pièce jointe."""
    path: Path = attachment.resolved_path

    if not path.exists() or not path.is_file():
        attachment.exists = False
        attachment.is_readable = False
        return IngestionIssue(
            code=IngestionIssueCode.MISSING_FILE,
            file_path=attachment.raw_path,
            message=f"Pièce jointe introuvable : {attachment.raw_path}",
        )

    attachment.exists = True
    attachment.size_bytes = path.stat().st_size

    if attachment.size_bytes == 0:
        attachment.is_readable = False
        return IngestionIssue(
            code=IngestionIssueCode.UNREADABLE_FILE,
            file_path=attachment.raw_path,
            message=f"Pièce jointe vide (0 octet) : {attachment.raw_path}",
        )

    try:
        with path.open("rb") as f:
            f.read(16)
        attachment.is_readable = True
    except OSError as exc:
        attachment.is_readable = False
        return IngestionIssue(
            code=IngestionIssueCode.UNREADABLE_FILE,
            file_path=attachment.raw_path,
            message=f"Impossible de lire {attachment.raw_path} : {exc}",
        )

    if attachment.file_type == AttachmentType.UNKNOWN:
        return IngestionIssue(
            code=IngestionIssueCode.UNSUPPORTED_ATTACHMENT,
            file_path=attachment.raw_path,
            message=f"Format de fichier non supporté : {attachment.raw_path}",
        )

    return None


def validate_claim_input(claim: ClaimInput) -> ClaimValidationResult:
    """Valide la complétude minimale et la conformité d'un `ClaimInput` avant extraction.

    Déclenche `invalid_input` sur non-conformité bloquante (identifiants manquants,
    description absente, date invalide, format de pièce non supporté) et signale
    `low_quality` / `needs_human_review` sur pièces vides ou manquantes.
    """
    error_codes: list[PipelineErrorCode] = []
    reasons: list[str] = []

    def _add_error(code: PipelineErrorCode, reason: str) -> None:
        if code not in error_codes:
            error_codes.append(code)
        reasons.append(reason)

    if not claim.claim_id.strip():
        _add_error(PipelineErrorCode.INVALID_INPUT, "Identifiant claim_id manquant.")

    if not claim.policy_id.strip():
        _add_error(PipelineErrorCode.INVALID_INPUT, "Identifiant policy_id manquant.")

    if not claim.incident_date.strip() or not ISO_DATE_RE.match(claim.incident_date.strip()):
        _add_error(
            PipelineErrorCode.INVALID_INPUT,
            f"Date d'incident absente ou invalide (attendu YYYY-MM-DD) : '{claim.incident_date}'.",
        )

    if not claim.incident_description.strip():
        _add_error(PipelineErrorCode.INVALID_INPUT, "Description du sinistre manquante.")

    if claim.estimated_amount_eur < 0:
        _add_error(PipelineErrorCode.INVALID_INPUT, "Montant estimé négatif invalide.")

    # Contrôle des pièces jointes
    for att in claim.attachments:
        if att.file_type == AttachmentType.UNKNOWN:
            _add_error(
                PipelineErrorCode.INVALID_INPUT,
                f"Format de pièce jointe non supporté : {att.raw_path}",
            )
        elif not att.exists:
            _add_error(
                PipelineErrorCode.NEEDS_HUMAN_REVIEW,
                f"Pièce jointe manquante : {att.raw_path}",
            )
        elif not att.is_readable or att.size_bytes == 0:
            _add_error(
                PipelineErrorCode.LOW_QUALITY,
                f"Pièce jointe illisible ou vide : {att.raw_path}",
            )

    # Consolidation des anomalies remontées lors du chargement (`loaders.py`)
    for issue in claim.issues:
        mapped = issue.code.to_pipeline_error()
        if mapped not in error_codes:
            error_codes.append(mapped)
        if issue.message not in reasons:
            reasons.append(issue.message)

    is_blocking = PipelineErrorCode.INVALID_INPUT in error_codes
    return ClaimValidationResult(
        is_valid=not is_blocking,
        error_codes=error_codes,
        reasons=reasons,
    )