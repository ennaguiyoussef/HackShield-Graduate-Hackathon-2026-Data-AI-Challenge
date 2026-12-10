"""Endpoints métriques et évaluation Holdout (Responsable : Youssef — Carte 12)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from vericlaim.api.dependencies import get_vericlaim_service
from vericlaim.api.service import VeriClaimService

router = APIRouter(prefix="/metrics", tags=["metrics"])
ServiceDep = Annotated[VeriClaimService, Depends(get_vericlaim_service)]


@router.get("")
def get_evaluation_metrics(service: ServiceDep) -> dict[str, object]:
    """Retourne le rapport Holdout et l'état de persistance temps réel."""
    return {**service.get_metrics(), "status": "ok"}
