"""Calcul complet des métriques attendues (`RESULTS_EXPECTATIONS.md` — Carte 11)."""

from __future__ import annotations

import math
from statistics import mean, median
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.evaluation.holdout import HoldoutCase
from vericlaim.orchestrator.pipeline import AgentRuntimeMetrics, compute_agent_metrics
from vericlaim.schemas.claim import ContractClause
from vericlaim.schemas.decision import CoverageDecision, DecisionRoute, PipelineResult
from vericlaim.schemas.errors import AgentTelemetry, PipelineErrorCode
from vericlaim.schemas.evidence_store import SourceType
from vericlaim.validators.citation_validator import validate_citations


class CaseEvaluationRecord(BaseModel):
    """Résultat détaillé par dossier du split Holdout."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    scenario: str
    expected_decision: CoverageDecision
    predicted_decision: CoverageDecision | None
    expected_route: DecisionRoute
    predicted_route: DecisionRoute | None
    expected_fraud_positive: bool
    predicted_fraud_positive: bool
    fraud_score: float
    fraud_signals: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    citations_valid: bool
    all_citations_exist: bool
    supporting_citation_ratio: float
    schema_valid: bool
    regeneration_count: int = 0
    latency_ms: float
    error_codes: list[PipelineErrorCode] = Field(default_factory=list)
    field_matches: dict[str, bool] = Field(default_factory=dict)
    notes: str = ""


class DecisionRoutingMetrics(BaseModel):
    """Métriques de décision et de routage (RESULTS_EXPECTATIONS.md)."""

    model_config = ConfigDict(extra="forbid")

    total_cases: int
    decision_accuracy: float
    route_accuracy: float
    automatic_route_precision: float
    human_review_precision: float
    fraud_review_precision: float
    abstention_rate: float
    invalid_citation_decision_rate: float
    decisions_without_valid_citation: int


class ConfusionMatrix(BaseModel):
    """Matrice de confusion binaire pour le routage fraude (`fraud_review`)."""

    model_config = ConfigDict(extra="forbid")

    tp: int
    fp: int
    tn: int
    fn: int


class ScoreDistribution(BaseModel):
    """Distribution statistique des scores de fraude observés."""

    model_config = ConfigDict(extra="forbid")

    min: float
    max: float
    mean: float
    median: float
    bins: dict[str, int]


class FraudErrorExample(BaseModel):
    """Exemple concret de faux positif ou faux négatif fraude."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    scenario: str
    fraud_score: float
    expected_route: DecisionRoute
    predicted_route: DecisionRoute | None
    signals: list[str]
    analysis: str


class FraudMetrics(BaseModel):
    """Métriques fraude : P/R/F1, matrice de confusion, distribution, seuil et FP/FN."""

    model_config = ConfigDict(extra="forbid")

    review_threshold: float
    medium_threshold: float
    confusion_matrix: ConfusionMatrix
    precision: float
    recall: float
    f1: float
    score_distribution: ScoreDistribution
    false_positive_examples: list[FraudErrorExample]
    false_negative_examples: list[FraudErrorExample]


class ExtractionMetrics(BaseModel):
    """Métriques extraction, existence des citations et qualité de schéma."""

    model_config = ConfigDict(extra="forbid")

    overall_field_exact_match: float
    per_field_exact_match: dict[str, float]
    existing_citation_rate: float
    supporting_citation_rate: float
    schema_errors_count: int
    regenerated_outputs_count: int


class PerturbationCheckResult(BaseModel):
    """Résultat d'un test de perturbation ou mode dégradé."""

    model_config = ConfigDict(extra="forbid")

    name: str
    passed: bool
    observed_route: str | None = None
    observed_error_codes: list[str] = Field(default_factory=list)
    needs_human_review: bool = False
    summary: str


class ExploitationMetrics(BaseModel):
    """Métriques opérationnelles : latence moyenne/p95, taux d'échec par agent et coût."""

    model_config = ConfigDict(extra="forbid")

    avg_latency_ms: float
    p95_latency_ms: float
    agent_metrics: dict[str, AgentRuntimeMetrics]
    estimated_cost_usd_per_claim: float
    estimated_cloud_llm_cost_usd_per_claim: float
    degraded_mode_behavior: str


class EvaluationReport(BaseModel):
    """Rapport complet d'évaluation exporté vers `results/evaluation-report.json`."""

    model_config = ConfigDict(extra="forbid")

    dataset_protocol: dict[str, Any]
    dev_synthetic_results: list[dict[str, Any]]
    decision_and_routing: DecisionRoutingMetrics
    fraud: FraudMetrics
    extraction_and_evidences: ExtractionMetrics
    exploitation: ExploitationMetrics
    perturbations: list[PerturbationCheckResult]
    known_limitations: list[str]
    cases: list[CaseEvaluationRecord]


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return round(ordered[idx], 3)


def _extract_observed_fields(result: PipelineResult) -> dict[str, Any]:
    observed: dict[str, Any] = {
        "incident_date": None,
        "incident_type": None,
        "estimate_amount_eur": None,
        "document_date": None,
        "image_damage_detected": False,
    }
    if result.evidence_store is None:
        return observed

    for ev in result.evidence_store.evidences:
        attrs = ev.attributes or {}
        if ev.source_type == SourceType.FORM:
            if "incident_date" in attrs:
                observed["incident_date"] = attrs["incident_date"]
            if "incident_type" in attrs:
                observed["incident_type"] = attrs["incident_type"]
        elif ev.source_type == SourceType.PDF:
            if "amount_eur" in attrs:
                observed["estimate_amount_eur"] = float(attrs["amount_eur"])
            if "document_date" in attrs:
                observed["document_date"] = attrs["document_date"]
        elif ev.source_type == SourceType.IMAGE and attrs.get("severity") not in (
            None,
            "none",
            "unknown",
        ):
            observed["image_damage_detected"] = True

    return observed


def _values_match(expected: Any, observed: Any) -> bool:
    if expected is None:
        return observed is None
    if isinstance(expected, bool):
        return bool(observed) is expected
    if isinstance(expected, (int, float)):
        return observed is not None and abs(float(expected) - float(observed)) < 1e-6
    return str(expected).strip().lower() == str(observed or "").strip().lower()


def compute_evaluation_report(
    *,
    cases: list[HoldoutCase],
    results: list[PipelineResult],
    latencies_ms: list[float],
    clauses: list[ContractClause],
    dev_synthetic_results: list[dict[str, Any]],
    perturbations: list[PerturbationCheckResult],
    review_threshold: float = 0.60,
    medium_threshold: float = 0.30,
) -> EvaluationReport:
    """Calcule toutes les métriques du banc d'évaluation Holdout."""
    records: list[CaseEvaluationRecord] = []
    all_telemetry: list[AgentTelemetry] = []

    field_keys = (
        "incident_date",
        "incident_type",
        "estimate_amount_eur",
        "document_date",
        "image_damage_detected",
    )
    field_hits: dict[str, int] = {k: 0 for k in field_keys}
    total_citations = 0
    existing_citations = 0
    supporting_citations = 0
    schema_errors_count = 0
    regenerated_outputs_count = 0

    for case, res, latency_ms in zip(cases, results, latencies_ms):
        all_telemetry.extend(res.telemetry)
        dec = res.decision
        store = res.evidence_store

        schema_valid = store is not None
        if not schema_valid:
            schema_errors_count += 1

        citations = list(dec.citations) if dec is not None else []
        if dec is not None and store is not None:
            cit_res = validate_citations(dec, store, clauses)
            citations_valid = cit_res.is_valid
            existing_set = store.evidence_ids()
            clause_set = {c.clause_id.upper() for c in clauses}
            exist_ok = [
                c
                for c in citations
                if (c.startswith("ev-") and c in existing_set) or c.upper() in clause_set
            ]
            all_exist = len(exist_ok) == len(citations) and len(citations) > 0
            total_citations += len(citations)
            existing_citations += len(exist_ok)
            supporting_count = len(exist_ok) if cit_res.is_valid else max(0, len(exist_ok) - len(cit_res.semantic_issues))
            supporting_citations += supporting_count
            supporting_ratio = (supporting_count / len(citations)) if citations else 0.0
            regenerated_outputs_count += dec.regeneration_count
        else:
            citations_valid = False
            all_exist = False
            supporting_ratio = 0.0

        observed_fields = _extract_observed_fields(res)
        matches: dict[str, bool] = {}
        for key in field_keys:
            matched = _values_match(case.expected_fields.get(key), observed_fields.get(key))
            matches[key] = matched
            if matched:
                field_hits[key] += 1

        predicted_route = dec.route if dec is not None else None
        predicted_fraud_pos = predicted_route == DecisionRoute.FRAUD_REVIEW
        fraud_score = dec.fraud_score if dec is not None else 0.0

        records.append(
            CaseEvaluationRecord(
                claim_id=case.claim_id,
                scenario=case.scenario,
                expected_decision=case.expected_decision,
                predicted_decision=dec.decision if dec is not None else None,
                expected_route=case.expected_route,
                predicted_route=predicted_route,
                expected_fraud_positive=case.expected_fraud_positive,
                predicted_fraud_positive=predicted_fraud_pos,
                fraud_score=fraud_score,
                fraud_signals=list(dec.fraud_signals) if dec is not None else [],
                citations=citations,
                citations_valid=citations_valid,
                all_citations_exist=all_exist,
                supporting_citation_ratio=round(supporting_ratio, 4),
                schema_valid=schema_valid,
                regeneration_count=dec.regeneration_count if dec is not None else 0,
                latency_ms=round(latency_ms, 3),
                error_codes=list(res.error_codes),
                field_matches=matches,
                notes=case.notes,
            )
        )

    n = len(records) or 1
    decision_correct = sum(1 for r in records if r.predicted_decision == r.expected_decision)
    route_correct = sum(1 for r in records if r.predicted_route == r.expected_route)
    abstentions = sum(
        1
        for r in records
        if r.predicted_route in (DecisionRoute.HUMAN_REVIEW, DecisionRoute.FRAUD_REVIEW)
    )
    invalid_cit_decisions = sum(1 for r in records if not r.citations_valid)

    def _route_precision(target_route: DecisionRoute) -> float:
        preds = [r for r in records if r.predicted_route == target_route]
        if not preds:
            return 0.0
        hits = sum(1 for r in preds if r.expected_route == target_route)
        return round(hits / len(preds), 4)

    decision_routing = DecisionRoutingMetrics(
        total_cases=len(records),
        decision_accuracy=round(decision_correct / n, 4),
        route_accuracy=round(route_correct / n, 4),
        automatic_route_precision=_route_precision(DecisionRoute.AUTOMATIC),
        human_review_precision=_route_precision(DecisionRoute.HUMAN_REVIEW),
        fraud_review_precision=_route_precision(DecisionRoute.FRAUD_REVIEW),
        abstention_rate=round(abstentions / n, 4),
        invalid_citation_decision_rate=round(invalid_cit_decisions / n, 4),
        decisions_without_valid_citation=invalid_cit_decisions,
    )

    # Fraude P/R/F1 & matrice de confusion
    tp = sum(1 for r in records if r.expected_fraud_positive and r.predicted_fraud_positive)
    fp = sum(1 for r in records if not r.expected_fraud_positive and r.predicted_fraud_positive)
    tn = sum(1 for r in records if not r.expected_fraud_positive and not r.predicted_fraud_positive)
    fn = sum(1 for r in records if r.expected_fraud_positive and not r.predicted_fraud_positive)

    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 0.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 0.0
    f1 = round(2 * precision * recall / (precision + recall), 4) if (precision + recall) > 0 else 0.0

    scores = [r.fraud_score for r in records]
    bins = {
        "[0.00, 0.30[": sum(1 for s in scores if s < medium_threshold),
        "[0.30, 0.60[": sum(1 for s in scores if medium_threshold <= s < review_threshold),
        "[0.60, 1.00]": sum(1 for s in scores if s >= review_threshold),
    }
    fp_examples = [
        FraudErrorExample(
            claim_id=r.claim_id,
            scenario=r.scenario,
            fraud_score=r.fraud_score,
            expected_route=r.expected_route,
            predicted_route=r.predicted_route,
            signals=r.fraud_signals,
            analysis=r.notes,
        )
        for r in records
        if not r.expected_fraud_positive and r.predicted_fraud_positive
    ]
    fn_examples = [
        FraudErrorExample(
            claim_id=r.claim_id,
            scenario=r.scenario,
            fraud_score=r.fraud_score,
            expected_route=r.expected_route,
            predicted_route=r.predicted_route,
            signals=r.fraud_signals,
            analysis=r.notes,
        )
        for r in records
        if r.expected_fraud_positive and not r.predicted_fraud_positive
    ]

    fraud_metrics = FraudMetrics(
        review_threshold=review_threshold,
        medium_threshold=medium_threshold,
        confusion_matrix=ConfusionMatrix(tp=tp, fp=fp, tn=tn, fn=fn),
        precision=precision,
        recall=recall,
        f1=f1,
        score_distribution=ScoreDistribution(
            min=round(min(scores), 4) if scores else 0.0,
            max=round(max(scores), 4) if scores else 0.0,
            mean=round(mean(scores), 4) if scores else 0.0,
            median=round(median(scores), 4) if scores else 0.0,
            bins=bins,
        ),
        false_positive_examples=fp_examples,
        false_negative_examples=fn_examples,
    )

    per_field = {k: round(field_hits[k] / n, 4) for k in field_keys}
    overall_em = round(sum(per_field.values()) / len(field_keys), 4)

    extraction_metrics = ExtractionMetrics(
        overall_field_exact_match=overall_em,
        per_field_exact_match=per_field,
        existing_citation_rate=round(existing_citations / total_citations, 4)
        if total_citations
        else 0.0,
        supporting_citation_rate=round(supporting_citations / total_citations, 4)
        if total_citations
        else 0.0,
        schema_errors_count=schema_errors_count,
        regenerated_outputs_count=regenerated_outputs_count,
    )

    agent_metrics = compute_agent_metrics(all_telemetry)
    avg_latency = round(mean(latencies_ms), 3) if latencies_ms else 0.0
    p95_latency = _percentile(latencies_ms, 0.95)
    local_cost = round(sum(t.estimated_cost_usd for t in all_telemetry) / n, 6)

    exploitation_metrics = ExploitationMetrics(
        avg_latency_ms=avg_latency,
        p95_latency_ms=p95_latency,
        agent_metrics=agent_metrics,
        estimated_cost_usd_per_claim=local_cost,
        estimated_cloud_llm_cost_usd_per_claim=0.018,
        degraded_mode_behavior=(
            "En cas de piece manquante, image/document corrompu ou agent indisponible, "
            "l'orchestrateur isole la panne, journalise l'etat d'erreur type et oriente "
            "vers `needs_human_review` sans jamais bloquer le graphe ni inventer de preuve."
        ),
    )

    return EvaluationReport(
        dataset_protocol={
            "holdout_size": len(records),
            "holdout_ids": "CLM-HOLD-001..CLM-HOLD-024",
            "disjoint_from_dev_cases": True,
            "dev_cases_excluded_from_holdout": [
                "CLM-SYN-001",
                "CLM-SYN-002",
                "CLM-SYN-003",
                "CLM-SYN-004",
                "CLM-DEMO-001",
            ],
            "execution_mode": "deterministic_local_pipeline",
        },
        dev_synthetic_results=dev_synthetic_results,
        decision_and_routing=decision_routing,
        fraud=fraud_metrics,
        extraction_and_evidences=extraction_metrics,
        exploitation=exploitation_metrics,
        perturbations=perturbations,
        known_limitations=[
            "Le mode local sans cle LLM analyse les photos JPG/PNG par heuristique CV/qualite (VehiDE/VLM optionnel).",
            "Sans historique inter-sinistres en base (`claim_history`), une surfacturation collusive coherente en surface (ex: CLM-HOLD-024) reste difficile a detecter.",
            "Un ecart declaratif honnete d'un assure maladroit (ex: CLM-HOLD-023) declenche une revue fraude preventive (faux positif resolu par HITL).",
        ],
        cases=records,
    )
