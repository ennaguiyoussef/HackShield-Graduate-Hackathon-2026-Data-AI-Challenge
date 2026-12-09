"""Endpoints métriques et évaluation Holdout (Responsable : Youssef — Carte 12)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/metrics", tags=["metrics"])


@router.get("")
def get_evaluation_metrics() -> dict[str, object]:
    """Retourne les métriques d'évaluation agrégées (placeholder Carte 12)."""
    return {"report": None, "status": "scaffold"}
