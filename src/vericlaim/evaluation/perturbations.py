"""Perturbations déterministes pour tester la robustesse du pipeline VeriClaim (Carte 10)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from vericlaim.ingestion.loaders import load_claim_file
from vericlaim.schemas.claim import ClaimInput


class PerturbationType(StrEnum):
    """Types de perturbations contrôlées sur un dossier de sinistre."""

    DELETED_ATTACHMENT = "deleted_attachment"
    MODIFIED_DATE_CONTRADICTION = "modified_date_contradiction"
    CORRUPTED_ATTACHMENT = "corrupted_attachment"


@dataclass(frozen=True)
class PerturbedClaimCase:
    """Dossier perturbé matérialisé dans un répertoire temporaire isolé."""

    perturbation_type: PerturbationType
    claim_dir: Path
    claim: ClaimInput
    description: str


def apply_perturbation_to_claim_dir(
    source_claim_dir: Path,
    target_claim_dir: Path,
    perturbation: PerturbationType,
    *,
    corrupted_date: str = "2025-01-01",
) -> PerturbedClaimCase:
    """Copie un dossier de sinistre vers `target_claim_dir` et applique une perturbation."""
    if target_claim_dir.exists():
        shutil.rmtree(target_claim_dir)
    shutil.copytree(source_claim_dir, target_claim_dir)

    if perturbation == PerturbationType.DELETED_ATTACHMENT:
        estimate_txt = target_claim_dir / "repair-estimate.txt"
        if estimate_txt.exists():
            estimate_txt.unlink()
        description = "Suppression de la pièce justificative 'repair-estimate.txt'."

    elif perturbation == PerturbationType.MODIFIED_DATE_CONTRADICTION:
        estimate_txt = target_claim_dir / "repair-estimate.txt"
        if estimate_txt.exists():
            updated = estimate_txt.read_text(encoding="utf-8").replace(
                "Date du devis: 2026-11-18",
                f"Date du devis: {corrupted_date}",
            )
            estimate_txt.write_text(updated, encoding="utf-8")
        description = f"Modification de la date du devis vers '{corrupted_date}' (antérieure au sinistre)."

    elif perturbation == PerturbationType.CORRUPTED_ATTACHMENT:
        estimate_txt = target_claim_dir / "repair-estimate.txt"
        if estimate_txt.exists():
            estimate_txt.write_bytes(b"\x00\xff\x00\xfeCORRUPTED_BINARY_STREAM\x00\x01")
        description = "Corruption binaire de la pièce 'repair-estimate.txt'."

    else:  # pragma: no cover
        raise ValueError(f"Perturbation inconnue : {perturbation}")

    claim = load_claim_file(target_claim_dir / "claim.json")
    return PerturbedClaimCase(
        perturbation_type=perturbation,
        claim_dir=target_claim_dir,
        claim=claim,
        description=description,
    )