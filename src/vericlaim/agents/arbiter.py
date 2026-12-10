"""Arbitre aveugle opérant UNIQUEMENT sur l'EvidenceStore validé (Carte 9).

Règles non négociables :
- Aucun accès disque ni aux pièces brutes (`enforce_blind_boundary`).
- Calcul exact du montant éligible après franchise (Clause C-05).
- Routage conforme : `automatic`, `human_review`, `fraud_review`.
- Contrôle 3 niveaux anti-hallucination via `validate_citations`.
"""

from __future__ import annotations

from vericlaim.agents.fraud_agent import FRAUD_MEDIUM_THRESHOLD, FRAUD_REVIEW_THRESHOLD
from vericlaim.schemas.claim import ContractClause
from vericlaim.schemas.decision import (
    CoverageDecision,
    DecisionOutput,
    DecisionRoute,
    FraudRiskLevel,
)
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import (
    ConsistencyStatus,
    EvidenceStore,
    SourceType,
)
from vericlaim.validators.blind_arbiter_guard import enforce_blind_boundary
from vericlaim.validators.citation_validator import validate_citations


def _extract_deductible_and_amount(store: EvidenceStore) -> tuple[float, float | None]:
    """Lit la franchise (EUR) et le montant de réparation de référence depuis l'EvidenceStore."""
    deductible_eur = 0.0
    estimate_amount: float | None = None
    declared_amount: float | None = None

    for ev in store.evidences:
        attrs = ev.attributes or {}
        if ev.source_type == SourceType.CONTRACT and "deductible_eur" in attrs:
            deductible_eur = float(attrs["deductible_eur"])
        elif ev.source_type == SourceType.PDF and "amount_eur" in attrs:
            estimate_amount = float(attrs["amount_eur"])
        elif ev.source_type == SourceType.FORM and "estimated_amount_eur" in attrs:
            declared_amount = float(attrs["estimated_amount_eur"])

    base_amount = estimate_amount if estimate_amount is not None else declared_amount
    return deductible_eur, base_amount


def _extract_contract_clauses_from_store(store: EvidenceStore) -> list[str]:
    clauses: list[str] = []
    for ev in store.evidences:
        attrs = ev.attributes or {}
        if ev.source_type == SourceType.CONTRACT and "clause_id" in attrs:
            cid = str(attrs["clause_id"]).upper()
            if cid not in clauses:
                clauses.append(cid)
    return clauses


def _infer_fraud_risk(store: EvidenceStore) -> FraudRiskLevel:
    if store.consistency.status == ConsistencyStatus.AMBIGUOUS:
        return FraudRiskLevel.UNKNOWN
    if any("unknown" in s.lower() or "indeterminee" in s.lower() for s in store.fraud.signals):
        return FraudRiskLevel.UNKNOWN
    if store.fraud.score >= FRAUD_REVIEW_THRESHOLD:
        return FraudRiskLevel.HIGH
    if store.fraud.score >= FRAUD_MEDIUM_THRESHOLD:
        return FraudRiskLevel.MEDIUM
    return FraudRiskLevel.LOW


def _supporting_evidence_ids(store: EvidenceStore) -> list[str]:
    """Sélectionne les `evidence_id` clés présents dans l'EvidenceStore pour tracer la décision."""
    priority_ids = (
        "ev-form-incident-date",
        "ev-form-incident-type",
        "ev-form-estimated-amount",
        "ev-pdf-estimate-amount",
        "ev-pdf-estimate-date",
        "ev-policy-collision-coverage",
        "ev-policy-no-collision-coverage",
        "ev-policy-out-of-dates",
    )
    existing = store.evidence_ids()
    selected: list[str] = [eid for eid in priority_ids if eid in existing]

    # Ajoute la première preuve image si présente
    for ev in store.by_source_type(SourceType.IMAGE):
        if ev.evidence_id not in selected:
            selected.append(ev.evidence_id)
            break

    return selected


class BlindArbiter:
    """Arbitre aveugle déterministe produisant une `DecisionOutput` vérifiée et traçable."""

    name: str = "blind_arbiter"

    def __init__(self, *, max_citation_attempts: int = 2) -> None:
        self._max_citation_attempts = max(1, max_citation_attempts)

    async def adjudicate(
        self,
        evidence_store: EvidenceStore,
        clauses: list[ContractClause],
    ) -> DecisionOutput:
        """Statue uniquement à partir de l'`EvidenceStore` isolé et des clauses contractuelles."""
        # Frontière stricte : garantit qu'aucune pièce brute ne traverse vers l'arbitre
        store = enforce_blind_boundary(evidence_store)
        valid_clause_ids = {c.clause_id.upper() for c in clauses}
        store_clauses = _extract_contract_clauses_from_store(store)

        deductible_eur, base_amount = _extract_deductible_and_amount(store)
        fraud_risk = _infer_fraud_risk(store)
        fraud_score = store.fraud.score
        fraud_signals = list(store.fraud.signals)

        has_out_of_dates = store.get_evidence("ev-policy-out-of-dates") is not None
        has_no_collision = store.get_evidence("ev-policy-no-collision-coverage") is not None
        has_c02 = "C-02" in store_clauses
        has_c03 = "C-03" in store_clauses
        has_c04 = "C-04" in store_clauses

        # Calcul de la confiance moyenne sur les preuves disponibles
        avg_conf = (
            round(sum(ev.confidence for ev in store.evidences) / len(store.evidences), 2)
            if store.evidences
            else 0.0
        )

        cited_clauses: list[str] = []
        decision: CoverageDecision
        route: DecisionRoute
        eligible_amount_eur: float | None = None
        needs_human_review: bool
        explanation: str
        error_codes: list[PipelineErrorCode] = []

        # ------------------------------------------------------------------
        # 1. Exclusion contractuelle claire (ex: panne mécanique C-02, hors dates, sans garantie)
        # ------------------------------------------------------------------
        if has_c02:
            decision = CoverageDecision.NOT_COVERED
            route = DecisionRoute.AUTOMATIC
            eligible_amount_eur = 0.0
            needs_human_review = False
            if "C-02" in valid_clause_ids or not valid_clause_ids:
                cited_clauses.append("C-02")
            explanation = (
                "Sinistre non couvert (decision automatique) : la panne mecanique sans collision "
                "assuree est exclue de la garantie dommages collision selon la clause C-02."
            )
        elif has_out_of_dates or has_no_collision:
            decision = CoverageDecision.NOT_COVERED
            route = DecisionRoute.AUTOMATIC
            eligible_amount_eur = 0.0
            needs_human_review = False
            if "C-01" in valid_clause_ids or not valid_clause_ids:
                cited_clauses.append("C-01")
            explanation = (
                "Sinistre non couvert (decision automatique) : les conditions de validite ou de "
                "garantie de la police ne sont pas remplies au titre de la clause C-01."
            )

        # ------------------------------------------------------------------
        # 2. Contradictions matérielles / risque élevé -> Revue fraude (C-01, C-04)
        # ------------------------------------------------------------------
        elif (
            store.consistency.status == ConsistencyStatus.INCONSISTENT
            or fraud_risk == FraudRiskLevel.HIGH
            or has_c04
        ):
            decision = CoverageDecision.UNDETERMINED
            route = DecisionRoute.FRAUD_REVIEW
            eligible_amount_eur = None
            needs_human_review = True
            error_codes.append(PipelineErrorCode.NEEDS_HUMAN_REVIEW)
            for cid in ("C-01", "C-04"):
                if cid in valid_clause_ids or not valid_clause_ids:
                    cited_clauses.append(cid)
            explanation = (
                "Decision suspendue et dossier oriente en revue fraude (Clause C-04) en raison "
                "d'incoherences materielles relevees entre les pieces (montants et/ou dates). "
                "Conformement a la clause C-04, un signal de risque ne constitue pas une preuve de fraude."
            )

        # ------------------------------------------------------------------
        # 3. Pièces manquantes / ambiguïté -> Revue humaine (C-03), jamais assimilé à une fraude
        # ------------------------------------------------------------------
        elif (
            store.consistency.status == ConsistencyStatus.AMBIGUOUS
            or fraud_risk == FraudRiskLevel.UNKNOWN
            or has_c03
            or base_amount is None
        ):
            decision = CoverageDecision.UNDETERMINED
            route = DecisionRoute.HUMAN_REVIEW
            eligible_amount_eur = None
            needs_human_review = True
            error_codes.append(PipelineErrorCode.NEEDS_HUMAN_REVIEW)
            if "C-03" in valid_clause_ids or not valid_clause_ids:
                cited_clauses.append("C-03")
            explanation = (
                "Decision indeterminee et orientation en revue humaine (Clause C-03) : "
                "des pieces justificatives sont manquantes ou insuffisantes pour statuer. "
                "L'absence de justificatif ne prouve pas une fraude et requiert un examen humain."
            )

        # ------------------------------------------------------------------
        # 4. Sinistre cohérent et couvert -> Calcul exact après franchise (C-01, C-05)
        # ------------------------------------------------------------------
        else:
            decision = CoverageDecision.COVERED
            route = DecisionRoute.AUTOMATIC
            eligible_amount_eur = round(max(0.0, base_amount - deductible_eur), 2)
            needs_human_review = False
            for cid in ("C-01", "C-05"):
                if cid in valid_clause_ids or not valid_clause_ids:
                    cited_clauses.append(cid)
            explanation = (
                f"Sinistre couvert (decision automatique, Clauses C-01 et C-05) : "
                f"les preuves sont coherentes. Montant eligible calcule apres deduction de la "
                f"franchise ({deductible_eur:.0f} EUR) sur un devis de {base_amount:.0f} EUR : "
                f"{eligible_amount_eur:.0f} EUR."
            )

        citations = cited_clauses + _supporting_evidence_ids(store)

        candidate = DecisionOutput(
            claim_id=store.claim_id,
            decision=decision,
            route=route,
            fraud_risk=fraud_risk,
            fraud_score=fraud_score,
            fraud_signals=fraud_signals,
            eligible_amount_eur=eligible_amount_eur,
            citations=citations,
            confidence=avg_conf,
            needs_human_review=needs_human_review,
            explanation=explanation,
            error_codes=error_codes,
        )

        # Contrôle 3 niveaux anti-hallucination avant sortie de l'arbitre
        check = validate_citations(
            candidate,
            store,
            clauses,
            attempt=1,
            max_attempts=self._max_citation_attempts,
        )
        if not check.is_valid:
            # Filtre strict sur les citations valides si régénération nécessaire
            cleaned = [c for c in candidate.citations if c not in check.invalid_citations]
            candidate = candidate.model_copy(
                update={
                    "citations": cleaned,
                    "regeneration_count": candidate.regeneration_count + 1,
                }
            )
            recheck = validate_citations(
                candidate,
                store,
                clauses,
                attempt=2,
                max_attempts=self._max_citation_attempts,
            )
            if not recheck.is_valid:
                merged_errors = list(candidate.error_codes)
                for code in (PipelineErrorCode.CITATION_INVALID, PipelineErrorCode.NEEDS_HUMAN_REVIEW):
                    if code not in merged_errors:
                        merged_errors.append(code)
                return candidate.model_copy(
                    update={
                        "decision": CoverageDecision.UNDETERMINED,
                        "route": DecisionRoute.HUMAN_REVIEW,
                        "eligible_amount_eur": None,
                        "needs_human_review": True,
                        "error_codes": merged_errors,
                        "explanation": (
                            "Escalade en revue humaine : validation des citations non satisfaite "
                            f"({'; '.join(recheck.invalid_citations + recheck.semantic_issues)})."
                        ),
                    }
                )

        return candidate