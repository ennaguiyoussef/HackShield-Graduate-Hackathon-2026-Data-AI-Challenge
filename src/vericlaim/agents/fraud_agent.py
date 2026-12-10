"""Agrégateur de risque de fraude explicable et calibré (Carte 8).

Principes non négociables (Clause C-04 & EVALUATION.md) :
- Un signal de risque n'est JAMAIS une preuve de fraude.
- Une pièce manquante (`ambiguous`) renvoie `fraud_risk = unknown` (jamais assimilée à une fraude).
- Chaque signal cite explicitement les `evidence_id` sources.
- Formulation strictement neutre et factuelle.
"""

from __future__ import annotations

import unicodedata
from datetime import date

from vericlaim.agents.base import FraudOutput
from vericlaim.schemas.decision import FraudRiskLevel
from vericlaim.schemas.evidence_store import (
    ConsistencyStatus,
    EvidenceItem,
    EvidenceStore,
    FraudAssessment,
    SourceType,
)

# Seuils calibrés et documentés pour le routage vers revue fraude
FRAUD_MEDIUM_THRESHOLD = 0.30
FRAUD_REVIEW_THRESHOLD = 0.60

# Pondérations additives explicables (chaque signal est vérifiable et borné dans [0..1])
WEIGHT_TEMPORAL_CONTRADICTION = 0.45
WEIGHT_MAJOR_AMOUNT_DISCREPANCY = 0.40
WEIGHT_ZONE_MISMATCH = 0.25
WEIGHT_SEVERITY_MISMATCH = 0.12
WEIGHT_CIRCUMSTANCE_RISK_CUE = 0.08
BASELINE_CLEAN_SCORE = 0.10


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _is_excluded_mechanical_failure(store: EvidenceStore) -> bool:
    for ev in store.evidences:
        attrs = ev.attributes or {}
        if ev.source_type == SourceType.CONTRACT and attrs.get("clause_id") == "C-02":
            return True
        if ev.source_type == SourceType.FORM:
            inc_type = str(attrs.get("incident_type", "")).strip().lower()
            desc = _strip_accents(str(attrs.get("description", "")))
            if inc_type == "mechanical_failure" or "engine failure" in desc or "panne moteur" in desc:
                return True
    return False


class ExplainableFraudAgent:
    """Calcule un score de risque de fraude explicable `[0..1]` à partir de l'EvidenceStore."""

    name: str = "fraud_agent"

    def __init__(
        self,
        *,
        medium_threshold: float = FRAUD_MEDIUM_THRESHOLD,
        review_threshold: float = FRAUD_REVIEW_THRESHOLD,
    ) -> None:
        self.medium_threshold = medium_threshold
        self.review_threshold = review_threshold

    async def score(self, evidence_store: EvidenceStore) -> FraudOutput:
        """Agrège les signaux observables citant des `evidence_id` avec formulation neutre."""
        form_evs = evidence_store.by_source_type(SourceType.FORM)
        pdf_evs = evidence_store.by_source_type(SourceType.PDF)
        image_evs = evidence_store.by_source_type(SourceType.IMAGE)

        # 1. Cas d'exclusion mécanique (Clause C-02) : pas d'exposition collision -> risque faible
        if _is_excluded_mechanical_failure(evidence_store):
            ref_ids = [
                ev.evidence_id
                for ev in evidence_store.evidences
                if ev.evidence_id in ("ev-form-incident-type", "ev-contract-clause-c-02")
            ]
            ref_tag = f"[{', '.join(ref_ids)}] " if ref_ids else ""
            return FraudOutput(
                fraud=FraudAssessment(
                    score=0.05,
                    signals=[
                        (f"{ref_tag}Sinistre declare comme panne mecanique hors garantie collision : "
                        f"aucun indicateur de risque eleve releve (seuil de revue : {self.review_threshold:.2f}).")
                    ],
                ),
                fraud_risk=FraudRiskLevel.LOW,
            )

        # 2. Cas pièce manquante / ambiguïté (Clause C-03, ex: CLM-SYN-002) :
        #    JAMAIS assimilé à une fraude -> fraud_risk = UNKNOWN
        missing_pdf = len(pdf_evs) == 0
        all_images_clear = len(image_evs) > 0 and all(
            (ev.attributes or {}).get("severity") in (None, "none", "unknown") for ev in image_evs
        )
        if evidence_store.consistency.status == ConsistencyStatus.AMBIGUOUS or missing_pdf:
            cited_ids = [ev.evidence_id for ev in (form_evs[:1] + image_evs[:1])]
            ref_tag = f"[{', '.join(cited_ids)}] " if cited_ids else ""
            return FraudOutput(
                fraud=FraudAssessment(
                    score=0.0,
                    signals=[
                        (f"{ref_tag}Evaluation du risque indeterminee (unknown) : pieces justificatives "
                        "incompletes ou insuffisantes. L'absence de justificatif ne constitue pas un "
                        "indicateur de fraude et requiert une revue humaine (Clause C-03).")
                    ],
                ),
                fraud_risk=FraudRiskLevel.UNKNOWN,
            )

        # Extraction des preuves comparables
        incident_date_ev: EvidenceItem | None = None
        description_ev: EvidenceItem | None = None
        declared_amount_ev: EvidenceItem | None = None
        for ev in form_evs:
            attrs = ev.attributes or {}
            if "incident_date" in attrs and incident_date_ev is None:
                incident_date_ev = ev
            if "description" in attrs and description_ev is None:
                description_ev = ev
            if "estimated_amount_eur" in attrs and declared_amount_ev is None:
                declared_amount_ev = ev

        estimate_amount_ev: EvidenceItem | None = None
        estimate_date_ev: EvidenceItem | None = None
        for ev in pdf_evs:
            attrs = ev.attributes or {}
            if "amount_eur" in attrs and estimate_amount_ev is None:
                estimate_amount_ev = ev
            if "document_date" in attrs and estimate_date_ev is None:
                estimate_date_ev = ev

        damaged_images = [
            ev
            for ev in image_evs
            if (ev.attributes or {}).get("severity") not in (None, "none", "unknown")
        ]

        raw_score = 0.0
        signals: list[str] = []

        # Signal A : Contradiction temporelle (devis antérieur à la date de l'incident)
        if incident_date_ev is not None and estimate_date_ev is not None:
            inc_str = str((incident_date_ev.attributes or {}).get("incident_date", ""))
            est_str = str((estimate_date_ev.attributes or {}).get("document_date", ""))
            inc_d = _parse_iso_date(inc_str)
            est_d = _parse_iso_date(est_str)
            if inc_d is not None and est_d is not None and est_d < inc_d:
                raw_score += WEIGHT_TEMPORAL_CONTRADICTION
                signals.append(
                    f"[{incident_date_ev.evidence_id}, {estimate_date_ev.evidence_id}] "
                    f"Incoherence temporelle observee : devis date du {est_str} anterieur a l'incident "
                    f"declare le {inc_str} (+{WEIGHT_TEMPORAL_CONTRADICTION:.2f} ; indicateur a verifier)."
                )

        # Signal B : Écart majeur entre montant déclaré et devis TTC
        if declared_amount_ev is not None and estimate_amount_ev is not None:
            declared_amt = float((declared_amount_ev.attributes or {})["estimated_amount_eur"])
            estimate_amt = float((estimate_amount_ev.attributes or {})["amount_eur"])
            diff = abs(declared_amt - estimate_amt)
            ratio = (diff / estimate_amt) if estimate_amt > 0 else (1.0 if diff > 0 else 0.0)
            if ratio > 0.35 or diff >= 1000.0:
                raw_score += WEIGHT_MAJOR_AMOUNT_DISCREPANCY
                signals.append(
                    f"[{declared_amount_ev.evidence_id}, {estimate_amount_ev.evidence_id}] "
                    f"Ecart de montant important observe : {declared_amt:.0f} EUR declares contre "
                    f"{estimate_amt:.0f} EUR sur le devis (+{WEIGHT_MAJOR_AMOUNT_DISCREPANCY:.2f} ; "
                    "verification documentaire recommandee)."
                )

        # Signal C : Disproportion sévérité déclarée vs sévérité visuelle
        if description_ev is not None and damaged_images:
            desc_norm = _strip_accents(str((description_ev.attributes or {}).get("description", "")))
            claims_major = any(k in desc_norm for k in ("major damage", "dommage majeur", "degats majeurs", "severe"))
            all_not_severe = all((ev.attributes or {}).get("severity") in ("minor", "moderate") for ev in damaged_images)
            if claims_major and all_not_severe:
                img_ids = ", ".join(ev.evidence_id for ev in damaged_images)
                raw_score += WEIGHT_SEVERITY_MISMATCH
                signals.append(
                    f"[{description_ev.evidence_id}, {img_ids}] "
                    "Ecart de severite observe entre la description declaree et les dommages visibles "
                    f"(+{WEIGHT_SEVERITY_MISMATCH:.2f} ; signal complementaire a verifier)."
                )

            # Signal D : Circonstances non corroborées (ex: incident nocturne allégué sans tiers)
            if any(k in desc_norm for k in ("alleged", "overnight", "nuit", "sans temoin")) and raw_score > 0:
                raw_score += WEIGHT_CIRCUMSTANCE_RISK_CUE
                signals.append(
                    f"[{description_ev.evidence_id}] Circonstances declarees peu corroborees "
                    f"(+{WEIGHT_CIRCUMSTANCE_RISK_CUE:.2f} ; element contextuel a verifier)."
                )

        # Signal E : Contradiction de zone déjà relevée par l'auditeur de cohérence
        for issue in evidence_store.consistency.issues:
            if "Contradiction de zone" in issue:
                raw_score += WEIGHT_ZONE_MISMATCH
                signals.append(
                    f"{issue} (+{WEIGHT_ZONE_MISMATCH:.2f} ; incoherence de zone a verifier)."
                )

        # Si aucun signal d'anomalie et pas d'images totalement vides -> score bas nominal
        if not signals:
            if all_images_clear:
                return FraudOutput(
                    fraud=FraudAssessment(
                        score=0.0,
                        signals=[
                            ("Evaluation indeterminee : aucune image ne confirme de dommage visible "
                            "(verification humaine recommandee, non assimilable a une fraude).")
                        ],
                    ),
                    fraud_risk=FraudRiskLevel.UNKNOWN,
                )
            ref_ids = [
                ev.evidence_id
                for ev in (incident_date_ev, estimate_amount_ev)
                if ev is not None
            ]
            ref_tag = f"[{', '.join(ref_ids)}] " if ref_ids else ""
            return FraudOutput(
                fraud=FraudAssessment(
                    score=BASELINE_CLEAN_SCORE,
                    signals=[
                        (f"{ref_tag}Aucune incoherence materielle ou temporelle detectee "
                        f"(seuil de revue : {self.review_threshold:.2f}).")
                    ],
                ),
                fraud_risk=FraudRiskLevel.LOW,
            )

        final_score = round(min(1.0, max(0.0, raw_score)), 2)

        if final_score >= self.review_threshold:
            risk_level = FraudRiskLevel.HIGH
            signals.append(
                f"Score agrege ({final_score:.2f}) >= seuil de revue ({self.review_threshold:.2f}) : "
                "orientation vers revue fraude recommandee. Ce score constitue un indicateur de priorisation "
                "et non une preuve de fraude (Clause C-04)."
            )
        elif final_score >= self.medium_threshold:
            risk_level = FraudRiskLevel.MEDIUM
            signals.append(
                f"Score agrege ({final_score:.2f}) dans la zone intermediaire "
                f"[{self.medium_threshold:.2f}, {self.review_threshold:.2f}[ : "
                "verification ciblee recommandee (non assimilable a une preuve de fraude)."
            )
        else:
            risk_level = FraudRiskLevel.LOW

        return FraudOutput(
            fraud=FraudAssessment(score=final_score, signals=signals),
            fraud_risk=risk_level,
        )