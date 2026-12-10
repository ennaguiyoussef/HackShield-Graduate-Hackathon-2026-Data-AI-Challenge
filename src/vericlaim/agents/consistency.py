"""Auditeur de cohérence multi-modale opérant uniquement sur l'EvidenceStore (Carte 8)."""

from __future__ import annotations

import unicodedata
from datetime import date

from vericlaim.agents.base import ConsistencyOutput
from vericlaim.schemas.evidence_store import (
    ConsistencyAssessment,
    ConsistencyStatus,
    EvidenceItem,
    EvidenceStore,
    SourceType,
)

# Seuils documentés d'écart de montant (Formulaire vs Devis)
AMOUNT_RATIO_THRESHOLD = 0.35
AMOUNT_ABS_DIFF_EUR_THRESHOLD = 1000.0

_ZONE_GROUPS: dict[str, str] = {
    "portiere avant gauche": "left",
    "aile avant gauche": "left",
    "cote gauche": "left",
    "lateral gauche": "left",
    "lateral": "left",
    "left": "left",
    "portiere avant droite": "right",
    "aile avant droite": "right",
    "cote droit": "right",
    "lateral droit": "right",
    "right": "right",
    "pare-chocs avant": "front",
    "capot": "front",
    "avant": "front",
    "front": "front",
    "pare-chocs arriere": "rear",
    "arriere": "rear",
    "rear": "rear",
}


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


def _extract_zone_sides(text: str) -> set[str]:
    norm = _strip_accents(text)
    sides: set[str] = set()
    for keyword, side in _ZONE_GROUPS.items():
        if keyword in norm:
            sides.add(side)
    return sides


def _is_mechanical_failure_case(store: EvidenceStore) -> bool:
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


class ConsistencyAuditorAgent:
    """Auditeur de cohérence multi-modale (dates, montants, zones, pièces manquantes)."""

    name: str = "consistency_auditor"

    async def audit(self, evidence_store: EvidenceStore) -> ConsistencyOutput:
        """Analyse les preuves de l'EvidenceStore et qualifie `consistent` / `ambiguous` / `inconsistent`."""
        form_evs = evidence_store.by_source_type(SourceType.FORM)
        pdf_evs = evidence_store.by_source_type(SourceType.PDF)
        image_evs = evidence_store.by_source_type(SourceType.IMAGE)
        audio_evs = evidence_store.by_source_type(SourceType.AUDIO)

        is_mechanical = _is_mechanical_failure_case(evidence_store)

        missing_modalities: list[str] = []
        issues: list[str] = []
        has_contradiction = False
        has_ambiguity = False

        # Extraction des preuves clés par rôle avec leurs evidence_id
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
        estimate_zone_ev: EvidenceItem | None = None

        for ev in pdf_evs:
            attrs = ev.attributes or {}
            if "amount_eur" in attrs and estimate_amount_ev is None:
                estimate_amount_ev = ev
            if "document_date" in attrs and estimate_date_ev is None:
                estimate_date_ev = ev
            if "zone" in attrs and estimate_zone_ev is None:
                estimate_zone_ev = ev

        # ------------------------------------------------------------------
        # 1. Contrôle des modalités manquantes (Ambiguïté != Fraude, Clause C-03)
        # ------------------------------------------------------------------
        if not form_evs:
            missing_modalities.append("form")
            has_ambiguity = True
            issues.append("Pieces declaratives manquantes : aucune preuve de type 'form' disponible.")

        if not pdf_evs:
            missing_modalities.append("pdf")
            has_ambiguity = True
            issues.append(
                "Piece justificative manquante : aucun devis ou facture de reparation ('pdf') "
                "fourni pour corroborer le montant declare (revue humaine requise, non assimilable a une fraude)."
            )

        if not image_evs and not is_mechanical:
            missing_modalities.append("image")
            has_ambiguity = True
            issues.append(
                "Piece visuelle manquante : aucune photographie de dommage ('image') fournie "
                "pour un sinistre de collision."
            )

        # Cas où des photos sont présentes mais ne montrent aucun dommage visible (ex: CLM-SYN-002)
        damaged_images = [
            ev
            for ev in image_evs
            if (ev.attributes or {}).get("severity") not in (None, "none", "unknown")
        ]
        if image_evs and not damaged_images and not is_mechanical:
            has_ambiguity = True
            img_ids = ", ".join(ev.evidence_id for ev in image_evs)
            issues.append(
                f"Preuve visuelle insuffisante ({img_ids}) : aucune image fournie ne montre de "
                "dommage notable pour corroborer le sinistre declare."
            )

        # Pour une panne mécanique exclue (C-02), pas de recoupement carrosserie/collision bloquant
        if is_mechanical:
            status = ConsistencyStatus.AMBIGUOUS if has_ambiguity else ConsistencyStatus.CONSISTENT
            return ConsistencyOutput(
                consistency=ConsistencyAssessment(status=status, issues=issues),
                missing_modalities=missing_modalities,
            )

        # ------------------------------------------------------------------
        # 2. Recoupement des dates : date du devis < date du sinistre (CLM-SYN-003)
        # ------------------------------------------------------------------
        if incident_date_ev is not None and estimate_date_ev is not None:
            inc_str = str((incident_date_ev.attributes or {}).get("incident_date", ""))
            est_str = str((estimate_date_ev.attributes or {}).get("document_date", ""))
            inc_d = _parse_iso_date(inc_str)
            est_d = _parse_iso_date(est_str)
            if inc_d is not None and est_d is not None and est_d < inc_d:
                has_contradiction = True
                issues.append(
                    f"Contradiction temporelle [{incident_date_ev.evidence_id}, {estimate_date_ev.evidence_id}] : "
                    f"la date du devis ({est_str}) est anterieure a la date declaree de l'incident ({inc_str})."
                )

        # ------------------------------------------------------------------
        # 3. Recoupement des montants : déclaré vs devis TTC (CLM-SYN-003)
        # ------------------------------------------------------------------
        if declared_amount_ev is not None and estimate_amount_ev is not None:
            declared_amt = float((declared_amount_ev.attributes or {})["estimated_amount_eur"])
            estimate_amt = float((estimate_amount_ev.attributes or {})["amount_eur"])
            diff = abs(declared_amt - estimate_amt)
            ratio = (diff / estimate_amt) if estimate_amt > 0 else (1.0 if diff > 0 else 0.0)
            if ratio > AMOUNT_RATIO_THRESHOLD or diff >= AMOUNT_ABS_DIFF_EUR_THRESHOLD:
                has_contradiction = True
                issues.append(
                    f"Contradiction de montant [{declared_amount_ev.evidence_id}, {estimate_amount_ev.evidence_id}] : "
                    f"montant declare de {declared_amt:.0f} EUR tres eloigne du devis de {estimate_amt:.0f} EUR "
                    f"(ecart {diff:.0f} EUR, {ratio * 100:.0f} %)."
                )

        # ------------------------------------------------------------------
        # 4. Recoupement des zones endommagées (Formulaire vs Devis vs Images)
        # ------------------------------------------------------------------
        declared_sides: set[str] = set()
        if description_ev is not None:
            declared_sides = _extract_zone_sides(str((description_ev.attributes or {}).get("description", "")))

        estimate_sides: set[str] = set()
        if estimate_zone_ev is not None:
            estimate_sides = _extract_zone_sides(str((estimate_zone_ev.attributes or {}).get("zone", "")))

        image_damage_sides: set[str] = set()
        for img_ev in damaged_images:
            image_damage_sides |= _extract_zone_sides(str((img_ev.attributes or {}).get("zone", "")))

        if declared_sides and estimate_sides and declared_sides.isdisjoint(estimate_sides):
            has_contradiction = True
            issues.append(
                f"Contradiction de zone [{description_ev.evidence_id}, {estimate_zone_ev.evidence_id}] : "  # type: ignore[union-attr]
                "la zone declaree ne correspond pas a la zone mentionnee sur le devis."
            )

        if estimate_sides and image_damage_sides and estimate_sides.isdisjoint(image_damage_sides):
            has_contradiction = True
            img_ids = ", ".join(ev.evidence_id for ev in damaged_images)
            issues.append(
                f"Contradiction de zone [{estimate_zone_ev.evidence_id}, {img_ids}] : "  # type: ignore[union-attr]
                "la zone reparee sur le devis ne correspond pas aux dommages visibles sur les photos."
            )

        # ------------------------------------------------------------------
        # 5. Recoupement sévérité déclarée vs sévérité visuelle
        # ------------------------------------------------------------------
        if description_ev is not None and damaged_images:
            desc_norm = _strip_accents(str((description_ev.attributes or {}).get("description", "")))
            claims_major = any(k in desc_norm for k in ("major damage", "dommage majeur", "degats majeurs", "severe"))
            all_not_severe = all((ev.attributes or {}).get("severity") in ("minor", "moderate") for ev in damaged_images)
            if claims_major and all_not_severe:
                img_ids = ", ".join(ev.evidence_id for ev in damaged_images)
                issues.append(
                    f"Disproportion de severite [{description_ev.evidence_id}, {img_ids}] : "
                    "dommages majeurs declares mais severite visuelle estimee moderee."
                )

        # ------------------------------------------------------------------
        # 6. Recoupement modalité audio optionnelle (si présente)
        # ------------------------------------------------------------------
        if audio_evs:
            audio_date_ev: EvidenceItem | None = None
            audio_zone_ev: EvidenceItem | None = None
            for ev in audio_evs:
                attrs = ev.attributes or {}
                if "incident_date" in attrs and audio_date_ev is None:
                    audio_date_ev = ev
                if "zone" in attrs and audio_zone_ev is None:
                    audio_zone_ev = ev

            if audio_date_ev is not None and incident_date_ev is not None:
                aud_d = _parse_iso_date(str((audio_date_ev.attributes or {}).get("incident_date", "")))
                inc_d = _parse_iso_date(str((incident_date_ev.attributes or {}).get("incident_date", "")))
                if aud_d is not None and inc_d is not None and aud_d != inc_d:
                    has_contradiction = True
                    issues.append(
                        f"Contradiction temporelle audio [{audio_date_ev.evidence_id}, {incident_date_ev.evidence_id}] : "
                        f"la date mentionnee a l'oral ({aud_d.isoformat()}) differe de la declaration ({inc_d.isoformat()})."
                    )

            if audio_zone_ev is not None and estimate_zone_ev is not None and estimate_sides:
                audio_sides = _extract_zone_sides(str((audio_zone_ev.attributes or {}).get("zone", "")))
                if audio_sides and audio_sides.isdisjoint(estimate_sides):
                    has_contradiction = True
                    issues.append(
                        f"Contradiction de zone audio [{audio_zone_ev.evidence_id}, {estimate_zone_ev.evidence_id}] : "
                        "la zone decrite dans le temoignage audio differe de la zone reparee sur le devis."
                    )

        # Statut final déterministe
        if has_contradiction:
            status = ConsistencyStatus.INCONSISTENT
        elif has_ambiguity:
            status = ConsistencyStatus.AMBIGUOUS
        else:
            status = ConsistencyStatus.CONSISTENT

        return ConsistencyOutput(
            consistency=ConsistencyAssessment(status=status, issues=issues),
            missing_modalities=missing_modalities,
        )