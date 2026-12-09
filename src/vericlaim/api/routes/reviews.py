"""Endpoints file de revue humaine HITL (Responsable : Youssef — Carte 12)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/reviews", tags=["reviews"])


@router.get("")
def list_pending_reviews() -> dict[str, object]:
    """Retourne la file de revue humaine/fraude en attente (placeholder Carte 12)."""
    return {"items": [], "status": "scaffold"}
