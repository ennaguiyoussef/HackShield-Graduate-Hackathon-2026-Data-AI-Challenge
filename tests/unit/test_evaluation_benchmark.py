"""Tests unitaires du banc d'évaluation Holdout et des métriques (Carte 11)."""

from __future__ import annotations

import json
from pathlib import Path

from vericlaim.evaluation import build_holdout_dataset, run_evaluation_suite

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_holdout_dataset_is_disjoint_from_visible_synthetic_cases(tmp_path: Path) -> None:
    cases = build_holdout_dataset(tmp_path / "holdout")
    assert len(cases) == 24
    ids = {c.claim_id for c in cases}
    assert len(ids) == 24
    assert all(cid.startswith("CLM-HOLD-") for cid in ids)
    assert ids.isdisjoint({"CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004", "CLM-DEMO-001"})


def test_evaluation_suite_metrics_and_exports(tmp_path: Path) -> None:
    example_decision, report = run_evaluation_suite(output_dir=tmp_path, write_files=True)

    # 1. Fichiers exportés conformes à RESULTS_EXPECTATIONS.md
    example_path = tmp_path / "example-decision.json"
    report_path = tmp_path / "evaluation-report.json"
    assert example_path.is_file()
    assert report_path.is_file()

    loaded_example = json.loads(example_path.read_text(encoding="utf-8"))
    assert loaded_example == example_decision
    assert loaded_example["claim_id"] == "CLM-SYN-001"
    assert loaded_example["decision"] == "covered"
    assert loaded_example["route"] == "automatic"
    assert loaded_example["eligible_amount_eur"] == 1550
    assert loaded_example["needs_human_review"] is False
    assert "C-01" in loaded_example["citations"] and "C-05" in loaded_example["citations"]

    # 2. 4/4 cas synthétiques visibles + CLM-DEMO-001
    assert len(report.dev_synthetic_results) == 5
    assert all(row["passed"] is True for row in report.dev_synthetic_results)

    # 3. Décision & routage sur split Holdout séparé (0 % citations invalides obligatoire)
    dr = report.decision_and_routing
    assert dr.total_cases == 24
    assert dr.invalid_citation_decision_rate == 0.0
    assert dr.decisions_without_valid_citation == 0
    assert dr.decision_accuracy >= 0.85
    assert dr.route_accuracy >= 0.85

    # 4. Fraude : P/R/F1, matrice de confusion, distribution et exemples FP/FN
    fr = report.fraud
    cm = fr.confusion_matrix
    assert cm.tp + cm.fp + cm.tn + cm.fn == 24
    assert fr.f1 >= 0.75
    assert len(fr.false_positive_examples) >= 1
    assert len(fr.false_negative_examples) >= 1
    assert sum(fr.score_distribution.bins.values()) == 24

    # 5. Extraction & preuves
    ex = report.extraction_and_evidences
    assert ex.existing_citation_rate == 1.0
    assert ex.supporting_citation_rate == 1.0
    assert ex.overall_field_exact_match >= 0.90
    assert ex.schema_errors_count == 0

    # 6. Exploitation & perturbations
    op = report.exploitation
    assert op.p95_latency_ms >= op.avg_latency_ms >= 0.0
    assert "form_agent" in op.agent_metrics
    assert "blind_arbiter" in op.agent_metrics
    assert len(report.perturbations) == 4
    assert all(p.passed for p in report.perturbations)
