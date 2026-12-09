"""Endpoints dossiers et arbitrage VeriClaim (Responsable : Youssef — Carte 12)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/claims", tags=["claims"])


@router.get("")
def list_claims() -> dict[str, object]:
    """Liste les dossiers disponibles (placeholder prêt à brancher sur ingestion/storage)."""
    return {"items": [], "status": "scaffold"}


@router.post("/{claim_id}/evaluate")
def evaluate_claim(claim_id: str) -> dict[str, object]:
    """Lance l'orchestrateur déterministe sur un dossier (placeholder Carte 12)."""
    return {"claim_id": claim_id, "status": "not_implemented_yet"}
