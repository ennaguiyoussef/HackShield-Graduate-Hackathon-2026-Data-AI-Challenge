"""Classification déterministe des pièces jointes et du domaine automobile (Carte 6)."""

from __future__ import annotations

import unicodedata
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.schemas.claim import AttachmentType, ClaimInput

EXTENSION_MAP: dict[str, AttachmentType] = {
    ".jpg": AttachmentType.IMAGE,
    ".jpeg": AttachmentType.IMAGE,
    ".png": AttachmentType.IMAGE,
    ".svg": AttachmentType.IMAGE,
    ".webp": AttachmentType.IMAGE,
    ".pdf": AttachmentType.PDF,
    ".txt": AttachmentType.TEXT,
    ".md": AttachmentType.TEXT,
    ".mp3": AttachmentType.AUDIO,
    ".wav": AttachmentType.AUDIO,
    ".m4a": AttachmentType.AUDIO,
    ".ogg": AttachmentType.AUDIO,
}

_AUTO_KEYWORDS: frozenset[str] = frozenset(
    {
        "auto",
        "vehicule",
        "voiture",
        "collision",
        "choc",
        "parking",
        "stationnement",
        "pare-chocs",
        "portiere",
        "aile",
        "pare-brise",
        "capot",
        "moteur",
        "engine",
        "mechanical_failure",
        "impact",
        "lateral",
        "car",
        "bumper",
        "accident",
        "route",
    }
)

_NON_AUTO_KEYWORDS: frozenset[str] = frozenset(
    {
        "habitation",
        "incendie maison",
        "degat des eaux",
        "appartement",
        "toiture",
        "plomberie",
        "sante",
        "hospitalisation",
        "dentaire",
        "voyage",
        "bagage",
        "vol avion",
        "home",
        "health",
        "travel",
        "life",
    }
)


class DomainClassificationResult(BaseModel):
    """Résultat déterministe de la classification domaine auto."""

    model_config = ConfigDict(extra="forbid")

    domain: str
    is_auto_domain: bool
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str
    modality_counts: dict[str, int] = Field(default_factory=dict)


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def classify_attachment(file_path: str | Path, declared_type: str | None = None) -> AttachmentType:
    """Identifie le type d'une pièce jointe via son extension, avec repli sur le type déclaré."""
    ext = Path(file_path).suffix.lower()
    if ext in EXTENSION_MAP:
        return EXTENSION_MAP[ext]

    if declared_type:
        try:
            return AttachmentType(declared_type.lower())
        except ValueError:
            pass

    return AttachmentType.UNKNOWN


def classify_claim_domain(claim: ClaimInput) -> DomainClassificationResult:
    """Vérifie de façon déterministe que le dossier relève du domaine automobile (`auto`)."""
    modality_counts: dict[str, int] = {}
    for att in claim.attachments:
        key = str(att.file_type)
        modality_counts[key] = modality_counts.get(key, 0) + 1

    declared_domain = _strip_accents(claim.domain.strip())
    if declared_domain != "auto":
        return DomainClassificationResult(
            domain=declared_domain or "unknown",
            is_auto_domain=False,
            confidence=1.0,
            reason=f"Domaine déclaré '{claim.domain}' hors périmètre automobile ('auto').",
            modality_counts=modality_counts,
        )

    corpus = _strip_accents(
        f"{claim.incident_type} {claim.incident_description} {claim.incident_location or ''}"
    )
    auto_hits = [kw for kw in _AUTO_KEYWORDS if kw in corpus]
    non_auto_hits = [kw for kw in _NON_AUTO_KEYWORDS if kw in corpus]

    if non_auto_hits and not auto_hits:
        return DomainClassificationResult(
            domain="out_of_scope",
            is_auto_domain=False,
            confidence=0.95,
            reason=(
                "Contenu hors périmètre automobile détecté "
                f"(mots-clés : {', '.join(sorted(non_auto_hits))})."
            ),
            modality_counts=modality_counts,
        )

    confidence = 1.0 if auto_hits else 0.8
    return DomainClassificationResult(
        domain="auto",
        is_auto_domain=True,
        confidence=confidence,
        reason="Dossier classifié dans le domaine automobile ('auto').",
        modality_counts=modality_counts,
    )