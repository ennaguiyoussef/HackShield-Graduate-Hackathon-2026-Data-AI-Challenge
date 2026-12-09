"""Coordinateur déterministe statique `asyncio` (Responsable : Youssef — Carte 6).

Règle d'architecture non négociable :
- Étapes, retries et états d'erreur sont décidés par du code statique, jamais par un LLM.
- Les spécialistes (Form, Doc, Image) tournent en parallèle et écrivent dans l'EvidenceStore.
- L'arbitre ne reçoit QUE l'EvidenceStore validé, jamais les pièces brutes.
"""

from __future__ import annotations

# À implémenter lors de la Carte 6.
