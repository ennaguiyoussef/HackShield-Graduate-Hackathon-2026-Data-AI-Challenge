"""Endpoints dossiers et arbitrage VeriClaim (Responsable : Youssef — Carte 12)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from vericlaim.api.dependencies import get_vericlaim_service
from vericlaim.api.service import EvaluateClaimRequest, VeriClaimService

router = APIRouter(prefix="/claims", tags=["claims"])
ServiceDep = Annotated[VeriClaimService, Depends(get_vericlaim_service)]


@router.get("")
def list_claims(service: ServiceDep) -> dict[str, object]:
    """Liste les dossiers démo et synthétiques avec leur statut persisté."""
    return {"items": service.list_catalog_claims(), "status": "ok"}


@router.get("/{claim_id}")
def get_claim(claim_id: str, service: ServiceDep) -> dict[str, object]:
    """Retourne les détails d'un dossier, son EvidenceStore et sa dernière décision."""
    try:
        return service.get_claim_detail(claim_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Dossier introuvable : {claim_id}") from exc


@router.post("/{claim_id}/evaluate")
async def evaluate_claim(
    claim_id: str,
    service: ServiceDep,
    payload: EvaluateClaimRequest | None = None,
) -> dict[str, object]:
    """Exécute la chaîne multimodale complète (normale ou perturbée) et persiste le résultat."""
    try:
        perturbation = payload.perturbation if payload else None
        return await service.evaluate_claim(claim_id, perturbation=perturbation)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Dossier introuvable : {claim_id}") from exc
