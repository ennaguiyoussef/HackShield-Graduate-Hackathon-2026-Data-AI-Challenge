"""Dépendances injectables FastAPI VeriClaim (surchargeables en tests)."""

from __future__ import annotations

from functools import lru_cache

from vericlaim.api.service import VeriClaimService


@lru_cache(maxsize=1)
def get_vericlaim_service() -> VeriClaimService:
    """Retourne le singleton `VeriClaimService` pour les routeurs FastAPI."""
    return VeriClaimService()
