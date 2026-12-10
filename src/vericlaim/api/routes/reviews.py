"""Endpoints file de revue humaine HITL (Responsable : Youssef — Carte 12)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from vericlaim.api.dependencies import get_vericlaim_service
from vericlaim.api.service import ReviewDecisionRequest, VeriClaimService
from vericlaim.storage.repository import StorageError

router = APIRouter(prefix="/reviews", tags=["reviews"])
ServiceDep = Annotated[VeriClaimService, Depends(get_vericlaim_service)]


@router.get("")
def list_reviews(
    service: ServiceDep,
    status: Annotated[str | None, Query()] = "pending",
    queue_type: Annotated[str | None, Query()] = None,
) -> dict[str, object]:
    """Retourne la file de revue humaine / fraude."""
    items = service.list_reviews(review_status=status, queue_type=queue_type)
    return {"items": items, "status": "ok"}


@router.post("/{review_id}/decide")
def decide_review(
    review_id: str,
    payload: ReviewDecisionRequest,
    service: ServiceDep,
) -> dict[str, object]:
    """Enregistre la décision du gestionnaire humain sur un dossier en revue."""
    try:
        updated = service.decide_review(review_id, payload)
        return {"item": updated, "status": "ok"}
    except StorageError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
