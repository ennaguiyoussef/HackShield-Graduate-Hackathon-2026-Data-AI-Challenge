"""Routeurs REST FastAPI VeriClaim."""

from vericlaim.api.routes.claims import router as claims_router
from vericlaim.api.routes.metrics import router as metrics_router
from vericlaim.api.routes.reviews import router as reviews_router

__all__ = ["claims_router", "metrics_router", "reviews_router"]
