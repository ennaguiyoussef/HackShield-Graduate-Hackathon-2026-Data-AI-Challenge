"""Agent spécialiste d'extraction du formulaire de déclaration de sinistre (Carte 4)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from vericlaim.agents.base import ExtractionOutput
from vericlaim.schemas.claim import ClaimInput
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceItem, SourceType

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_ZONE_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("aile avant gauche", "aile avant gauche"),
    ("portiere avant gauche", "portiere avant gauche"),
    ("lateral gauche", "cote gauche"),
    ("cote gauche", "cote gauche"),
    ("aile avant droite", "aile avant droite"),
    ("portiere avant droite", "portiere avant droite"),
    ("lateral droit", "cote droit"),
    ("cote droit", "cote droit"),
    ("pare-chocs avant", "pare-chocs avant"),
    ("pare-chocs arriere", "pare-chocs arriere"),
    ("pare-brise", "pare-brise"),
    ("capot", "capot"),
    ("toit", "toit"),
    ("arriere", "arriere"),
    ("avant", "avant"),
)


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def _format_amount(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}"


def _extract_declared_zones(description: str) -> list[str]:
    norm = _strip_accents(description)
    found: list[str] = []
    for needle, canonical in _ZONE_KEYWORDS:
        if needle in norm and canonical not in found:
            found.append(canonical)
    return found


def _has_explicit_amount(claim: ClaimInput) -> bool:
    if claim.estimated_amount_eur > 0:
        return True
    incident = claim.raw_data.get("incident")
    if isinstance(incident, dict) and incident.get("estimated_amount_eur") is not None:
        return True
    return "estimated_amount_eur" in claim.raw_data and claim.raw_data["estimated_amount_eur"] is not None


class FormAgent:
    """Extrait les preuves structurées du formulaire de sinistre (`source_type='form'`)."""

    name: str = "form_agent"

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        """Produit des `EvidenceItem` tracés pour date, type, description et montant déclaré."""
        evidences: list[EvidenceItem] = []
        error_codes: list[PipelineErrorCode] = []
        warnings: list[str] = []

        # 1. Date de l'incident
        incident_date = claim.incident_date.strip()
        if incident_date and ISO_DATE_RE.match(incident_date):
            evidences.append(
                EvidenceItem(
                    evidence_id="ev-form-incident-date",
                    source_type=SourceType.FORM,
                    source_ref="claim.json#/incident/date",
                    claim=f"La date du sinistre declaree est le {incident_date}.",
                    confidence=1.0,
                    attributes={"incident_date": incident_date},
                )
            )
        else:
            error_codes.append(PipelineErrorCode.LOW_QUALITY)
            warnings.append(
                "Date d'incident absente ou non conforme au format YYYY-MM-DD dans le formulaire."
            )

        # 2. Type d'incident
        incident_type = claim.incident_type.strip()
        if incident_type:
            evidences.append(
                EvidenceItem(
                    evidence_id="ev-form-incident-type",
                    source_type=SourceType.FORM,
                    source_ref="claim.json#/incident/type",
                    claim=f"Le type de sinistre declare est : {incident_type}.",
                    confidence=1.0,
                    attributes={
                        "incident_type": incident_type,
                        "reported_by": claim.reported_by,
                    },
                )
            )

        # 3. Description (et localisation / zones déclarées)
        description = claim.incident_description.strip()
        if description:
            attrs: dict[str, Any] = {"description": description}
            if claim.incident_location:
                attrs["location"] = claim.incident_location.strip()
            declared_zones = _extract_declared_zones(description)
            if declared_zones:
                attrs["declared_zones"] = declared_zones

            evidences.append(
                EvidenceItem(
                    evidence_id="ev-form-incident-description",
                    source_type=SourceType.FORM,
                    source_ref="claim.json#/incident/description",
                    claim=f"Description declaree du sinistre : {description}",
                    confidence=0.95,
                    attributes=attrs,
                )
            )
        else:
            if PipelineErrorCode.LOW_QUALITY not in error_codes:
                error_codes.append(PipelineErrorCode.LOW_QUALITY)
            warnings.append("Description de l'incident absente dans le formulaire.")

        # 4. Montant estimé déclaré
        if _has_explicit_amount(claim):
            amount_value: int | float = (
                int(claim.estimated_amount_eur)
                if float(claim.estimated_amount_eur).is_integer()
                else round(float(claim.estimated_amount_eur), 2)
            )
            evidences.append(
                EvidenceItem(
                    evidence_id="ev-form-estimated-amount",
                    source_type=SourceType.FORM,
                    source_ref="claim.json#/incident/estimated_amount_eur",
                    claim=(
                        f"Le montant estime declare dans le formulaire est de "
                        f"{_format_amount(claim.estimated_amount_eur)} EUR."
                    ),
                    confidence=0.98,
                    attributes={"estimated_amount_eur": amount_value},
                )
            )
        else:
            warnings.append("Montant estime non renseigne dans le formulaire.")

        # 5. Date de déclaration (utile pour l'auditeur de cohérence temporelle)
        if claim.declared_at and claim.declared_at.strip():
            declared_at = claim.declared_at.strip()
            evidences.append(
                EvidenceItem(
                    evidence_id="ev-form-declared-at",
                    source_type=SourceType.FORM,
                    source_ref="claim.json#/declared_at",
                    claim=f"Le sinistre a ete declare le {declared_at}.",
                    confidence=1.0,
                    attributes={"declared_at": declared_at},
                )
            )

        if not evidences and PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
            error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
            warnings.append("Aucune preuve exploitable extraite du formulaire.")

        return ExtractionOutput(
            evidences=evidences,
            error_codes=error_codes,
            warnings=warnings,
        )