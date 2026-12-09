"""Modèles Pydantic v2 de décision, routage et lettre (Responsable : Youssef — Carte 2).

Alignement strict sur `results/example-decision.json` (`RESULTS_EXPECTATIONS.md`) :
- `claim_id`, `decision` (`covered` | `not_covered` | `undetermined`)
- `route` (`automatic` | `human_review` | `fraud_review`)
- `fraud_score`, `fraud_signals`, `eligible_amount_eur`, `citations`, `confidence`,
  `needs_human_review`, `explanation`, et `LetterDraft`.
"""

from __future__ import annotations

# À implémenter lors de la Carte 2 (gel des interfaces) avec Pydantic v2.
