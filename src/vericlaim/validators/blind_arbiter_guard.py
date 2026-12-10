"""Garde-fou d'isolation garantissant que l'arbitre reste aveugle aux pièces brutes (Carte 9)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vericlaim.schemas.evidence_store import EvidenceStore


class BlindArbiterBoundaryError(TypeError):
    """Erreur levée si une pièce brute ou un objet hors EvidenceStore tente d'atteindre l'arbitre."""


def _assert_no_raw_handles(obj: Any, path: str = "$") -> None:
    """Vérifie récursivement qu'aucun objet Path ou flux binaire n'est embarqué dans la structure."""
    if isinstance(obj, (Path, bytes, bytearray, memoryview)):
        raise BlindArbiterBoundaryError(
            f"Violation frontiere arbitre aveugle a '{path}' : type interdit {type(obj).__name__}."
        )
    if isinstance(obj, dict):
        for key, value in obj.items():
            _assert_no_raw_handles(value, f"{path}.{key}")
    elif isinstance(obj, (list, tuple, set)):
        for idx, item in enumerate(obj):
            _assert_no_raw_handles(item, f"{path}[{idx}]")


def enforce_blind_boundary(payload: Any) -> EvidenceStore:
    """Garantit que l'arbitre ne reçoit qu'une copie isolée et validée d'un `EvidenceStore`.

    Rejette tout `ClaimInput`, `Attachment`, `Path` ou dictionnaire brut non conforme.
    """
    if not isinstance(payload, EvidenceStore):
        raise BlindArbiterBoundaryError(
            "L'arbitre aveugle accepte uniquement un EvidenceStore valide, "
            f"recu : {type(payload).__name__}."
        )

    serialized = payload.to_contract_dict()
    _assert_no_raw_handles(serialized)
    return EvidenceStore.model_validate(serialized)