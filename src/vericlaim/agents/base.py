"""Interfaces gelées des agents VeriClaim pour le développement parallèle (Carte 2)."""

from __future__ import annotations

from typing import Any, Protocol


class SpecialistAgent(Protocol):
    """Agent d'extraction lisant les pièces brutes et produisant des preuves typées."""

    name: str

    async def extract(self, claim_context: dict[str, Any]) -> list[dict[str, Any]]:
        """Extrait des `EvidenceItem` conformes à `contracts/evidence-store.schema.json`."""


class ReasoningAgent(Protocol):
    """Agent de raisonnement aval opérant uniquement sur l'EvidenceStore et le contrat."""

    name: str

    async def analyze(self, evidence_store: dict[str, Any]) -> dict[str, Any]:
        """Enrichit l'EvidenceStore (contrat, cohérence ou fraude) sans accès aux pièces brutes."""


class BlindArbiterAgent(Protocol):
    """Arbitre aveugle : reçoit UNIQUEMENT l'EvidenceStore validé, jamais les pièces brutes."""

    name: str

    async def adjudicate(
        self,
        evidence_store: dict[str, Any],
        contract_clauses: dict[str, str],
    ) -> dict[str, Any]:
        """Produit une décision structurée avec citations vérifiables."""
