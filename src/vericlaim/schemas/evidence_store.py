"""Modèles Pydantic v2 de l'EvidenceStore (Responsable : Youssef — Carte 2).

Alignement strict sur `contracts/evidence-store.schema.json` :
- `claim_id: str`, `domain: Literal["auto"]`
- `evidences: list[EvidenceItem]` (`evidence_id` regex `^ev-[a-z0-9-]+$`, `source_type`, `claim`, `confidence` [0..1])
- `fraud: FraudSummary` (`score` [0..1], `signals`)
- `consistency: ConsistencySummary` (`status` in `consistent|ambiguous|inconsistent`, `issues`)
"""

from __future__ import annotations

# À implémenter lors de la Carte 2 (gel des interfaces) avec Pydantic v2.
