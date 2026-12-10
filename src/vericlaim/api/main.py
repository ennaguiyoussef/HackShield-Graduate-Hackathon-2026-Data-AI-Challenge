"""Point d'entrée FastAPI VeriClaim (Responsable : Youssef — Carte 12)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from vericlaim import __version__
from vericlaim.api.dependencies import get_vericlaim_service
from vericlaim.api.routes import claims_router, metrics_router, reviews_router
from vericlaim.api.service import VeriClaimService
from vericlaim.config import get_settings


def create_app() -> FastAPI:
    """Construit l'application FastAPI avec CORS et routeurs versionnés."""
    settings = get_settings()
    app = FastAPI(
        title="VeriClaim API",
        version=__version__,
        description="Prototype multimodal de tri et d'arbitrage de sinistres auto (WISD-Team).",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins) or ["http://localhost:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["system"])
    def health(
        service: Annotated[VeriClaimService, Depends(get_vericlaim_service)],
    ) -> dict[str, object]:
        return {
            **service.health(),
            "version": __version__,
        }

    app.include_router(claims_router, prefix="/api/v1")
    app.include_router(reviews_router, prefix="/api/v1")
    app.include_router(metrics_router, prefix="/api/v1")
    return app


app = create_app()
