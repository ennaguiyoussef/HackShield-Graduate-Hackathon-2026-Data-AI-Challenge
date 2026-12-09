"""Interface de persistance commune pour Supabase et SQLite local (Responsable : Youssef)."""

from __future__ import annotations

from typing import Any, Protocol


class ClaimRepository(Protocol):
    """Contrat de persistance aligné sur `sql/supabase_schema.sql`."""

    def upsert_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        """Enregistre ou met à jour un dossier de sinistre."""

    def save_evidence_store(self, claim_id: str, store_payload: dict[str, Any]) -> dict[str, Any]:
        """Persiste une version validée de l'EvidenceStore."""

    def save_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        """Persiste une décision d'arbitrage et le projet de lettre."""

    def list_human_reviews(self, status: str = "pending") -> list[dict[str, Any]]:
        """Liste les dossiers en file de revue humaine ou fraude."""

    def log_agent_run(self, telemetry: dict[str, Any]) -> dict[str, Any]:
        """Enregistre la télémétrie d'exécution (latence, statut, coût)."""
