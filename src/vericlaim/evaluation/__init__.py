"""Banc d'évaluation Holdout, perturbations et métriques (Responsable : Abderrahim — Carte 11)."""

from vericlaim.evaluation.holdout import HoldoutCase, build_holdout_dataset
from vericlaim.evaluation.metrics import EvaluationReport, compute_evaluation_report
from vericlaim.evaluation.perturbations import (
    PerturbationType,
    PerturbedClaimCase,
    apply_perturbation_to_claim_dir,
)

__all__ = [
    "EvaluationReport",
    "HoldoutCase",
    "PerturbationType",
    "PerturbedClaimCase",
    "VehideBenchmarkReport",
    "apply_perturbation_to_claim_dir",
    "build_example_decision_payload",
    "build_holdout_dataset",
    "compute_evaluation_report",
    "run_evaluation_suite",
    "run_vehide_benchmark",
]


def __getattr__(name: str) -> object:
    if name in {"build_example_decision_payload", "run_evaluation_suite"}:
        from vericlaim.evaluation import runner

        return getattr(runner, name)
    if name in {"VehideBenchmarkReport", "run_vehide_benchmark"}:
        from vericlaim.evaluation import vehide_benchmark

        return getattr(vehide_benchmark, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
