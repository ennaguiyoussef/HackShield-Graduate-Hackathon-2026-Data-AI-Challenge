"""Générateur de split Holdout synthétique indépendant (Carte 11).

Séparé des 4 cas visibles (`CLM-SYN-001`..`004`) afin d'évaluer la généralisation
et les limites réelles (faux positifs / faux négatifs) sans fuite de données.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.ingestion.loaders import load_claim_file
from vericlaim.schemas.claim import ClaimInput, PolicyInput
from vericlaim.schemas.decision import CoverageDecision, DecisionRoute


class HoldoutCase(BaseModel):
    """Dossier du split Holdout indépendant avec vérité terrain et champs attendus."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    scenario: str
    claim: ClaimInput
    policy: PolicyInput
    expected_decision: CoverageDecision
    expected_route: DecisionRoute
    expected_fraud_positive: bool
    expected_eligible_amount_eur: float | None = None
    expected_fields: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


def _write_svg_image(path: Path, zone: str, *, damaged: bool) -> None:
    """Génère une image vectorielle synthétique lisible par `ImageAgent`."""
    if damaged:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700" viewBox="0 0 1200 700">\n'
            f"  <title>Dommage synthetique sur {zone}</title>\n"
            f"  <desc>Vehicule avec dommage visible sur {zone}.</desc>\n"
            '  <rect width="1200" height="700" fill="#eef2f5"/>\n'
            '  <rect x="420" y="260" width="240" height="140" fill="#dc4b4b" stroke="#a82222" stroke-width="8"/>\n'
            '  <text x="55" y="80" font-size="32" fill="#243746">DONNEE SYNTHETIQUE - DOMMAGE</text>\n'
            f'  <text x="55" y="125" font-size="24" fill="#425563">Zone a analyser : {zone}</text>\n'
            "</svg>\n"
        )
    else:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700" viewBox="0 0 1200 700">\n'
            f"  <title>Vue synthetique intacte ({zone})</title>\n"
            f"  <desc>Vehicule sans dommage notable sur {zone}.</desc>\n"
            '  <rect width="1200" height="700" fill="#edf4f1"/>\n'
            '  <rect x="350" y="250" width="500" height="180" fill="#a9ccd1" stroke="#29443d" stroke-width="8"/>\n'
            '  <text x="55" y="80" font-size="32" fill="#29443d">DONNEE SYNTHETIQUE - VUE CONTROLE</text>\n'
            f'  <text x="55" y="125" font-size="24" fill="#42635b">{zone} : aucun dommage notable</text>\n'
            "</svg>\n"
        )
    path.write_text(svg, encoding="utf-8")


def _write_estimate_txt(
    path: Path,
    *,
    ref: str,
    zone: str,
    amount_eur: float,
    doc_date: str,
) -> None:
    """Génère un devis de réparation synthétique lisible par `DocAgent`."""
    content = (
        "DOCUMENT SYNTHETIQUE - DEVIS DE REPARATION\n"
        f"Reference: {ref}\n"
        "Vehicule: modele fictif VC-HOLD\n"
        f"Zone: {zone}\n"
        f"Montant total TTC: {amount_eur} EUR\n"
        f"Date du devis: {doc_date}\n"
    )
    path.write_text(content, encoding="utf-8")


def _materialize_case(
    target_dir: Path,
    *,
    claim_id: str,
    scenario: str,
    policy: PolicyInput,
    incident_date: str,
    incident_type: str,
    description: str,
    declared_amount_eur: float,
    estimate_amount_eur: float | None,
    estimate_date: str | None,
    estimate_zone: str | None,
    image_zone: str | None,
    image_damaged: bool = True,
    corrupt_estimate: bool = False,
    expected_decision: CoverageDecision,
    expected_route: DecisionRoute,
    expected_fraud_positive: bool,
    expected_eligible_amount_eur: float | None,
    notes: str,
) -> HoldoutCase:
    case_dir = target_dir / claim_id
    case_dir.mkdir(parents=True, exist_ok=True)
    attachments: list[dict[str, str]] = []

    if image_zone is not None:
        slug = "clear" if not image_damaged else "damage"
        img_name = f"photo-{slug}.svg"
        _write_svg_image(case_dir / img_name, image_zone, damaged=image_damaged)
        attachments.append({"type": "image", "path": img_name})

    if corrupt_estimate:
        est_name = "repair-estimate.txt"
        (case_dir / est_name).write_bytes(b"\x00\xff\x00\xfeCORRUPTED_BINARY_STREAM\x00\x01")
        attachments.append({"type": "pdf", "path": est_name})
    elif estimate_amount_eur is not None and estimate_date is not None and estimate_zone is not None:
        est_name = "repair-estimate.txt"
        _write_estimate_txt(
            case_dir / est_name,
            ref=f"DEV-{claim_id}",
            zone=estimate_zone,
            amount_eur=int(estimate_amount_eur)
            if float(estimate_amount_eur).is_integer()
            else estimate_amount_eur,
            doc_date=estimate_date,
        )
        attachments.append({"type": "pdf", "path": est_name})

    claim_payload = {
        "claim_id": claim_id,
        "domain": "auto",
        "declared_at": f"{incident_date}T10:00:00Z",
        "incident": {
            "date": incident_date,
            "type": incident_type,
            "location": "Zone urbaine synthetique",
            "description": description,
            "estimated_amount_eur": declared_amount_eur,
        },
        "policy": policy.model_dump(mode="json"),
        "attachments": attachments,
    }
    claim_json_path = case_dir / "claim.json"
    claim_json_path.write_text(json.dumps(claim_payload, indent=2), encoding="utf-8")

    claim_obj = load_claim_file(claim_json_path)
    return HoldoutCase(
        claim_id=claim_id,
        scenario=scenario,
        claim=claim_obj,
        policy=policy,
        expected_decision=expected_decision,
        expected_route=expected_route,
        expected_fraud_positive=expected_fraud_positive,
        expected_eligible_amount_eur=expected_eligible_amount_eur,
        expected_fields={
            "incident_date": incident_date,
            "incident_type": incident_type,
            "estimate_amount_eur": None if corrupt_estimate else estimate_amount_eur,
            "document_date": None if corrupt_estimate else estimate_date,
            "image_damage_detected": (image_zone is not None and image_damaged),
        },
        notes=notes,
    )


def build_holdout_dataset(target_dir: Path) -> list[HoldoutCase]:
    """Construit 24 dossiers synthétiques indépendants pour l'évaluation Holdout."""
    target_dir.mkdir(parents=True, exist_ok=True)

    pol_std_200 = PolicyInput(
        policy_id="POL-HOLD-001",
        product="auto-standard",
        effective_from="2026-01-01",
        effective_to="2026-12-31",
        coverage=["collision_damage"],
        deductible_eur=200,
    )
    pol_prem_350 = PolicyInput(
        policy_id="POL-HOLD-002",
        product="auto-premium",
        effective_from="2026-01-01",
        effective_to="2026-12-31",
        coverage=["collision_damage", "glass", "theft"],
        deductible_eur=350,
    )
    pol_prem_150 = PolicyInput(
        policy_id="POL-HOLD-003",
        product="auto-premium",
        effective_from="2026-03-01",
        effective_to="2026-12-31",
        coverage=["collision_damage", "glass"],
        deductible_eur=150,
    )
    pol_std_500 = PolicyInput(
        policy_id="POL-HOLD-004",
        product="auto-standard",
        effective_from="2026-06-01",
        effective_to="2026-12-31",
        coverage=["collision_damage"],
        deductible_eur=500,
    )
    pol_basic = PolicyInput(
        policy_id="POL-HOLD-005",
        product="auto-basic",
        effective_from="2026-01-01",
        effective_to="2026-12-31",
        coverage=["third_party_liability"],
        deductible_eur=0,
    )

    specs: list[dict[str, Any]] = [
        # --- 7 cas covered / automatic ---
        {
            "claim_id": "CLM-HOLD-001",
            "scenario": "covered_collision_front_bumper",
            "policy": pol_std_200,
            "incident_date": "2026-07-12",
            "incident_type": "collision",
            "description": "Choc sur pare-chocs avant a faible allure en sortie de parking.",
            "declared_amount_eur": 1200,
            "estimate_amount_eur": 1200,
            "estimate_date": "2026-07-14",
            "estimate_zone": "pare-chocs avant",
            "image_zone": "pare-chocs avant",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 1000.0,
            "notes": "Collision couverte avec franchise 200 EUR.",
        },
        {
            "claim_id": "CLM-HOLD-002",
            "scenario": "covered_collision_right_door",
            "policy": pol_prem_350,
            "incident_date": "2026-08-03",
            "incident_type": "collision",
            "description": "Accrochage sur portiere avant droite dans une rue etroite.",
            "declared_amount_eur": 2400,
            "estimate_amount_eur": 2350,
            "estimate_date": "2026-08-05",
            "estimate_zone": "portiere avant droite",
            "image_zone": "portiere avant droite",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 2000.0,
            "notes": "Ecart minime (50 EUR) couvert apres franchise 350 EUR.",
        },
        {
            "claim_id": "CLM-HOLD-003",
            "scenario": "covered_collision_rear_bumper",
            "policy": pol_prem_150,
            "incident_date": "2026-09-10",
            "incident_type": "collision",
            "description": "Impact sur pare-chocs arriere lors d'un freinage en file.",
            "declared_amount_eur": 950,
            "estimate_amount_eur": 950,
            "estimate_date": "2026-09-11",
            "estimate_zone": "pare-chocs arriere",
            "image_zone": "pare-chocs arriere",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 800.0,
            "notes": "Petit sinistre arriere couvert apres franchise 150 EUR.",
        },
        {
            "claim_id": "CLM-HOLD-004",
            "scenario": "covered_collision_left_fender",
            "policy": pol_std_500,
            "incident_date": "2026-10-02",
            "incident_type": "collision",
            "description": "Choc lateral sur aile avant gauche contre un plot.",
            "declared_amount_eur": 3100,
            "estimate_amount_eur": 3000,
            "estimate_date": "2026-10-04",
            "estimate_zone": "aile avant gauche",
            "image_zone": "aile avant gauche",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 2500.0,
            "notes": "Collision aile gauche couverte apres franchise 500 EUR.",
        },
        {
            "claim_id": "CLM-HOLD-005",
            "scenario": "covered_collision_left_door",
            "policy": pol_std_200,
            "incident_date": "2026-05-19",
            "incident_type": "collision",
            "description": "Frottement sur portiere avant gauche lors d'un creneau.",
            "declared_amount_eur": 1600,
            "estimate_amount_eur": 1650,
            "estimate_date": "2026-05-20",
            "estimate_zone": "portiere avant gauche",
            "image_zone": "portiere avant gauche",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 1450.0,
            "notes": "Collision laterale couverte.",
        },
        {
            "claim_id": "CLM-HOLD-006",
            "scenario": "covered_collision_hood",
            "policy": pol_prem_350,
            "incident_date": "2026-04-11",
            "incident_type": "collision",
            "description": "Choc sur capot avant suite a un accrochage urbain.",
            "declared_amount_eur": 2100,
            "estimate_amount_eur": 2100,
            "estimate_date": "2026-04-12",
            "estimate_zone": "capot",
            "image_zone": "capot",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 1750.0,
            "notes": "Capot avant couvert apres franchise 350 EUR.",
        },
        {
            "claim_id": "CLM-HOLD-007",
            "scenario": "covered_collision_right_fender",
            "policy": pol_prem_150,
            "incident_date": "2026-06-22",
            "incident_type": "collision",
            "description": "Impact sur aile avant droite en sortant du garage.",
            "declared_amount_eur": 1450,
            "estimate_amount_eur": 1450,
            "estimate_date": "2026-06-24",
            "estimate_zone": "aile avant droite",
            "image_zone": "aile avant droite",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 1300.0,
            "notes": "Aile avant droite couverte apres franchise 150 EUR.",
        },
        # --- 5 cas not_covered / automatic ---
        {
            "claim_id": "CLM-HOLD-008",
            "scenario": "excluded_mechanical_failure_1",
            "policy": pol_prem_350,
            "incident_date": "2026-07-05",
            "incident_type": "mechanical_failure",
            "description": "Panne moteur sans collision sur voie rapide.",
            "declared_amount_eur": 2900,
            "estimate_amount_eur": 2900,
            "estimate_date": "2026-07-06",
            "estimate_zone": "compartiment moteur",
            "image_zone": None,
            "expected_decision": CoverageDecision.NOT_COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 0.0,
            "notes": "Exclusion C-02 pour panne mecanique sans collision.",
        },
        {
            "claim_id": "CLM-HOLD-009",
            "scenario": "excluded_mechanical_failure_2",
            "policy": pol_std_200,
            "incident_date": "2026-09-18",
            "incident_type": "mechanical_failure",
            "description": "Engine failure without a collision during highway drive.",
            "declared_amount_eur": 4100,
            "estimate_amount_eur": 4100,
            "estimate_date": "2026-09-19",
            "estimate_zone": "moteur",
            "image_zone": None,
            "expected_decision": CoverageDecision.NOT_COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 0.0,
            "notes": "Exclusion C-02 anglophone.",
        },
        {
            "claim_id": "CLM-HOLD-010",
            "scenario": "out_of_effective_dates_before",
            "policy": pol_std_500,  # 2026-06-01 -> 2026-12-31
            "incident_date": "2026-04-15",
            "incident_type": "collision",
            "description": "Choc sur pare-chocs avant survenu avant prise d'effet du contrat.",
            "declared_amount_eur": 1700,
            "estimate_amount_eur": 1700,
            "estimate_date": "2026-04-16",
            "estimate_zone": "pare-chocs avant",
            "image_zone": "pare-chocs avant",
            "image_damaged": True,
            "expected_decision": CoverageDecision.NOT_COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 0.0,
            "notes": "Hors dates d'effet de la police (Clause C-01).",
        },
        {
            "claim_id": "CLM-HOLD-011",
            "scenario": "out_of_effective_dates_after",
            "policy": pol_prem_150,  # 2026-03-01 -> 2026-12-31
            "incident_date": "2027-01-10",
            "incident_type": "collision",
            "description": "Choc sur portiere avant gauche apres expiration du contrat.",
            "declared_amount_eur": 1500,
            "estimate_amount_eur": 1500,
            "estimate_date": "2027-01-12",
            "estimate_zone": "portiere avant gauche",
            "image_zone": "portiere avant gauche",
            "image_damaged": True,
            "expected_decision": CoverageDecision.NOT_COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 0.0,
            "notes": "Sinistre posterieur a l'expiration du contrat (C-01).",
        },
        {
            "claim_id": "CLM-HOLD-012",
            "scenario": "no_collision_coverage_third_party",
            "policy": pol_basic,
            "incident_date": "2026-08-25",
            "incident_type": "collision",
            "description": "Choc sur pare-chocs arriere couvert uniquement en responsabilite civile.",
            "declared_amount_eur": 1300,
            "estimate_amount_eur": 1300,
            "estimate_date": "2026-08-26",
            "estimate_zone": "pare-chocs arriere",
            "image_zone": "pare-chocs arriere",
            "image_damaged": True,
            "expected_decision": CoverageDecision.NOT_COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 0.0,
            "notes": "Police third_party_liability sans garantie collision.",
        },
        # --- 5 cas undetermined / human_review ---
        {
            "claim_id": "CLM-HOLD-013",
            "scenario": "missing_estimate_document_1",
            "policy": pol_std_200,
            "incident_date": "2026-09-01",
            "incident_type": "collision",
            "description": "Choc sur pare-chocs avant sans devis joint.",
            "declared_amount_eur": 2200,
            "estimate_amount_eur": None,
            "estimate_date": None,
            "estimate_zone": None,
            "image_zone": "pare-chocs avant",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.HUMAN_REVIEW,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": None,
            "notes": "Devis manquant -> C-03 revue humaine, pas fraude.",
        },
        {
            "claim_id": "CLM-HOLD-014",
            "scenario": "missing_estimate_document_2",
            "policy": pol_prem_350,
            "incident_date": "2026-10-14",
            "incident_type": "collision",
            "description": "Accrochage portiere avant droite, devis en attente.",
            "declared_amount_eur": 1800,
            "estimate_amount_eur": None,
            "estimate_date": None,
            "estimate_zone": None,
            "image_zone": "portiere avant droite",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.HUMAN_REVIEW,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": None,
            "notes": "Piece manquante -> revue humaine C-03.",
        },
        {
            "claim_id": "CLM-HOLD-015",
            "scenario": "missing_damage_photo_on_collision",
            "policy": pol_std_200,
            "incident_date": "2026-07-29",
            "incident_type": "collision",
            "description": "Choc sur pare-chocs arriere, aucune photo transmise.",
            "declared_amount_eur": 1350,
            "estimate_amount_eur": 1350,
            "estimate_date": "2026-07-30",
            "estimate_zone": "pare-chocs arriere",
            "image_zone": None,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.HUMAN_REVIEW,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": None,
            "notes": "Aucune photo fournie sur collision -> revue humaine C-03.",
        },
        {
            "claim_id": "CLM-HOLD-016",
            "scenario": "photo_shows_no_visible_damage",
            "policy": pol_prem_150,
            "incident_date": "2026-08-12",
            "incident_type": "collision",
            "description": "Choc allege sur pare-chocs avant, photo intacte.",
            "declared_amount_eur": 1400,
            "estimate_amount_eur": 1400,
            "estimate_date": "2026-08-13",
            "estimate_zone": "pare-chocs avant",
            "image_zone": "pare-chocs avant",
            "image_damaged": False,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.HUMAN_REVIEW,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": None,
            "notes": "Image sans dommage notable -> C-03 revue humaine.",
        },
        {
            "claim_id": "CLM-HOLD-017",
            "scenario": "corrupted_estimate_low_quality",
            "policy": pol_std_200,
            "incident_date": "2026-11-02",
            "incident_type": "collision",
            "description": "Choc sur portiere avant gauche avec devis illisible.",
            "declared_amount_eur": 1950,
            "estimate_amount_eur": None,
            "estimate_date": None,
            "estimate_zone": None,
            "image_zone": "portiere avant gauche",
            "image_damaged": True,
            "corrupt_estimate": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.HUMAN_REVIEW,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": None,
            "notes": "Fichier binaire corrompu -> low_quality + revue humaine.",
        },
        # --- 5 cas undetermined / fraud_review (expected_fraud_positive=True) ---
        {
            "claim_id": "CLM-HOLD-018",
            "scenario": "fraud_predated_quote_and_amount_gap",
            "policy": pol_std_500,
            "incident_date": "2026-11-10",
            "incident_type": "collision",
            "description": "Choc sur portiere avant gauche avec dommages declares importants.",
            "declared_amount_eur": 7800,
            "estimate_amount_eur": 1600,
            "estimate_date": "2026-10-25",
            "estimate_zone": "portiere avant gauche",
            "image_zone": "portiere avant gauche",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.FRAUD_REVIEW,
            "expected_fraud_positive": True,
            "expected_eligible_amount_eur": None,
            "notes": "Devis antidate + ecart montant majeur -> revue fraude C-04.",
        },
        {
            "claim_id": "CLM-HOLD-019",
            "scenario": "fraud_predated_quote_and_zone_mismatch",
            "policy": pol_std_200,
            "incident_date": "2026-09-20",
            "incident_type": "collision",
            "description": "Choc sur pare-chocs avant survenu en ville.",
            "declared_amount_eur": 1900,
            "estimate_amount_eur": 1850,
            "estimate_date": "2026-09-12",
            "estimate_zone": "pare-chocs arriere",
            "image_zone": "pare-chocs arriere",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.FRAUD_REVIEW,
            "expected_fraud_positive": True,
            "expected_eligible_amount_eur": None,
            "notes": "Devis antidate (0.45) + contradiction zone avant/arriere (0.25).",
        },
        {
            "claim_id": "CLM-HOLD-020",
            "scenario": "fraud_amount_gap_and_zone_mismatch",
            "policy": pol_prem_350,
            "incident_date": "2026-10-08",
            "incident_type": "collision",
            "description": "Choc sur aile avant gauche suite a accrochage.",
            "declared_amount_eur": 5400,
            "estimate_amount_eur": 1400,
            "estimate_date": "2026-10-09",
            "estimate_zone": "pare-chocs arriere",
            "image_zone": "pare-chocs arriere",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.FRAUD_REVIEW,
            "expected_fraud_positive": True,
            "expected_eligible_amount_eur": None,
            "notes": "Ecart montant majeur (0.40) + zone gauche vs arriere (0.25).",
        },
        {
            "claim_id": "CLM-HOLD-021",
            "scenario": "fraud_predated_overnight_major_damage",
            "policy": pol_std_200,
            "incident_date": "2026-11-15",
            "incident_type": "collision",
            "description": "Major damage reported after an alleged overnight impact on portiere avant gauche.",
            "declared_amount_eur": 2400,
            "estimate_amount_eur": 2300,
            "estimate_date": "2026-11-01",
            "estimate_zone": "portiere avant gauche",
            "image_zone": "portiere avant gauche",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.FRAUD_REVIEW,
            "expected_fraud_positive": True,
            "expected_eligible_amount_eur": None,
            "notes": "Devis antidate (0.45) + disproportion severite (0.12) + nocturne (0.08).",
        },
        {
            "claim_id": "CLM-HOLD-022",
            "scenario": "fraud_triple_contradiction",
            "policy": pol_std_500,
            "incident_date": "2026-11-22",
            "incident_type": "collision",
            "description": "Degats majeurs declares sur pare-chocs avant.",
            "declared_amount_eur": 8900,
            "estimate_amount_eur": 1750,
            "estimate_date": "2026-11-10",
            "estimate_zone": "portiere avant droite",
            "image_zone": "portiere avant droite",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.FRAUD_REVIEW,
            "expected_fraud_positive": True,
            "expected_eligible_amount_eur": None,
            "notes": "Triple contradiction date + montant + zone.",
        },
        # --- 2 cas limites réalistes pour mesurer honnêtement FP et FN ---
        {
            "claim_id": "CLM-HOLD-023",
            "scenario": "realistic_false_positive_clumsy_claimant",
            "policy": pol_std_200,
            "incident_date": "2026-08-17",
            "incident_type": "collision",
            "description": "Choc pare-chocs avant estime grossierement par l'assure avant expertise.",
            "declared_amount_eur": 3500,
            "estimate_amount_eur": 1400,
            "estimate_date": "2026-08-19",
            "estimate_zone": "pare-chocs arriere",
            "image_zone": "pare-chocs arriere",
            "image_damaged": True,
            "expected_decision": CoverageDecision.COVERED,
            "expected_route": DecisionRoute.AUTOMATIC,
            "expected_fraud_positive": False,
            "expected_eligible_amount_eur": 1200.0,
            "notes": (
                "Faux positif attendu : assure maladroit surestimant le montant et confondant "
                "avant/arriere dans sa declaration, declenchant une revue fraude legitime."
            ),
        },
        {
            "claim_id": "CLM-HOLD-024",
            "scenario": "realistic_false_negative_collusive_overbilling",
            "policy": pol_prem_350,
            "incident_date": "2026-09-28",
            "incident_type": "collision",
            "description": "Frottement leger sur portiere avant gauche avec devis gonfle coherent.",
            "declared_amount_eur": 1950,
            "estimate_amount_eur": 1900,
            "estimate_date": "2026-09-29",
            "estimate_zone": "portiere avant gauche",
            "image_zone": "portiere avant gauche",
            "image_damaged": True,
            "expected_decision": CoverageDecision.UNDETERMINED,
            "expected_route": DecisionRoute.FRAUD_REVIEW,
            "expected_fraud_positive": True,
            "expected_eligible_amount_eur": None,
            "notes": (
                "Faux negatif attendu : surfacturation collusive ou les montants, dates et zones "
                "concordent en surface sans historique de sinistres ou chiffrage visuel."
            ),
        },
    ]

    return [_materialize_case(target_dir, **spec) for spec in specs]
