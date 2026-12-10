"""Exécuteur du banc d'évaluation Holdout exportant `results/` (Carte 11)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from vericlaim.agents.arbiter import BlindArbiter
from vericlaim.agents.base import ExtractionOutput
from vericlaim.agents.consistency import ConsistencyAuditorAgent
from vericlaim.agents.contract_rag import ContractRAGAgent, load_contract_clauses, load_policies
from vericlaim.agents.doc_agent import DocAgent
from vericlaim.agents.form_agent import FormAgent
from vericlaim.agents.fraud_agent import ExplainableFraudAgent
from vericlaim.agents.image_agent import ImageAgent
from vericlaim.agents.letter_agent import ClaimLetterAgent
from vericlaim.config import get_settings
from vericlaim.evaluation.holdout import build_holdout_dataset
from vericlaim.evaluation.metrics import (
    EvaluationReport,
    PerturbationCheckResult,
    compute_evaluation_report,
)
from vericlaim.evaluation.perturbations import PerturbationType, apply_perturbation_to_claim_dir
from vericlaim.ingestion.loaders import load_claim_file, load_claims_batch
from vericlaim.orchestrator.pipeline import VeriClaimOrchestrator
from vericlaim.schemas.claim import ClaimInput, ContractClause
from vericlaim.schemas.decision import DecisionOutput, DecisionRoute, PipelineResult
from vericlaim.schemas.errors import PipelineErrorCode


def _build_orchestrator(*, doc_agent: Any | None = None) -> VeriClaimOrchestrator:
    return VeriClaimOrchestrator(
        specialists=[FormAgent(), doc_agent or DocAgent(), ImageAgent(enable_vlm=False)],
        contract_agent=ContractRAGAgent(),
        consistency_agent=ConsistencyAuditorAgent(),
        fraud_agent=ExplainableFraudAgent(),
        arbiter_agent=BlindArbiter(),
        letter_agent=ClaimLetterAgent(),
    )


def build_example_decision_payload(decision: DecisionOutput) -> dict[str, Any]:
    """Formate `results/example-decision.json` selon `RESULTS_EXPECTATIONS.md`."""
    eligible = decision.eligible_amount_eur
    if eligible is not None and float(eligible).is_integer():
        eligible_val: int | float | None = int(eligible)
    else:
        eligible_val = eligible

    return {
        "claim_id": decision.claim_id,
        "decision": decision.decision.value,
        "route": decision.route.value,
        "fraud_score": decision.fraud_score,
        "fraud_signals": list(decision.fraud_signals),
        "eligible_amount_eur": eligible_val,
        "citations": list(decision.citations),
        "confidence": decision.confidence,
        "needs_human_review": decision.needs_human_review,
        "explanation": decision.explanation,
    }


async def _run_perturbation_checks(
    *,
    sample_dir: Path,
    clauses: list[ContractClause],
    policy: Any,
    tmp_dir: Path,
) -> list[PerturbationCheckResult]:
    orchestrator = _build_orchestrator()
    checks: list[PerturbationCheckResult] = []

    # 1. Suppression d'une pièce justificative
    del_case = apply_perturbation_to_claim_dir(
        sample_dir,
        tmp_dir / "pert_deleted",
        PerturbationType.DELETED_ATTACHMENT,
    )
    del_res = await orchestrator.run(del_case.claim, policy=policy, clauses=clauses)
    checks.append(
        PerturbationCheckResult(
            name="deleted_attachment",
            passed=(
                del_res.decision is not None
                and del_res.decision.route == DecisionRoute.HUMAN_REVIEW
                and del_res.decision.needs_human_review is True
            ),
            observed_route=del_res.decision.route.value if del_res.decision else None,
            observed_error_codes=[c.value for c in del_res.error_codes],
            needs_human_review=bool(del_res.decision and del_res.decision.needs_human_review),
            summary=del_case.description,
        )
    )

    # 2. Modification de date créant une contradiction temporelle
    date_case = apply_perturbation_to_claim_dir(
        sample_dir,
        tmp_dir / "pert_date",
        PerturbationType.MODIFIED_DATE_CONTRADICTION,
        corrupted_date="2025-01-01",
    )
    date_res = await orchestrator.run(date_case.claim, policy=policy, clauses=clauses)
    checks.append(
        PerturbationCheckResult(
            name="modified_date_contradiction",
            passed=(
                date_res.decision is not None
                and date_res.decision.route == DecisionRoute.FRAUD_REVIEW
                and date_res.decision.needs_human_review is True
            ),
            observed_route=date_res.decision.route.value if date_res.decision else None,
            observed_error_codes=[c.value for c in date_res.error_codes],
            needs_human_review=bool(date_res.decision and date_res.decision.needs_human_review),
            summary=date_case.description,
        )
    )

    # 3. Fichier corrompu / illisible -> low_quality + revue humaine
    corrupt_case = apply_perturbation_to_claim_dir(
        sample_dir,
        tmp_dir / "pert_corrupt",
        PerturbationType.CORRUPTED_ATTACHMENT,
    )
    corrupt_res = await orchestrator.run(corrupt_case.claim, policy=policy, clauses=clauses)
    checks.append(
        PerturbationCheckResult(
            name="corrupted_attachment",
            passed=(
                PipelineErrorCode.LOW_QUALITY in corrupt_res.error_codes
                and corrupt_res.decision is not None
                and corrupt_res.decision.needs_human_review is True
            ),
            observed_route=corrupt_res.decision.route.value if corrupt_res.decision else None,
            observed_error_codes=[c.value for c in corrupt_res.error_codes],
            needs_human_review=bool(corrupt_res.decision and corrupt_res.decision.needs_human_review),
            summary=corrupt_case.description,
        )
    )

    # 4. Panne d'un spécialiste (DocAgent indisponible) -> isolation & human_review
    class _FailingDocAgent:
        name = "doc_agent"

        async def extract(self, claim: ClaimInput) -> ExtractionOutput:
            raise RuntimeError("Simulated specialist failure")

    demo_claim = load_claim_file(sample_dir / "claim.json")
    degraded_orch = _build_orchestrator(doc_agent=_FailingDocAgent())
    deg_res = await degraded_orch.run(demo_claim, policy=policy, clauses=clauses)
    checks.append(
        PerturbationCheckResult(
            name="specialist_unavailable",
            passed=(
                PipelineErrorCode.EXTRACTION_FAILED in deg_res.error_codes
                and deg_res.decision is not None
                and deg_res.decision.route == DecisionRoute.HUMAN_REVIEW
                and deg_res.decision.needs_human_review is True
            ),
            observed_route=deg_res.decision.route.value if deg_res.decision else None,
            observed_error_codes=[c.value for c in deg_res.error_codes],
            needs_human_review=bool(deg_res.decision and deg_res.decision.needs_human_review),
            summary="Simulation d'indisponibilite de DocAgent : isolation de panne et escalade HITL.",
        )
    )

    return checks


async def _run_evaluation_async(
    *,
    output_dir: Path,
    write_files: bool,
) -> tuple[dict[str, Any], EvaluationReport]:
    settings = get_settings()
    clauses = load_contract_clauses(
        settings.synthetic_dataset_dir / "contracts" / "auto-policy-synthetic.md"
    )
    policies = load_policies(settings.synthetic_dataset_dir / "policies.json")
    syn_claims = load_claims_batch(settings.synthetic_dataset_dir / "claims.json")
    expected_syn = {
        row["claim_id"]: row
        for row in json.loads(
            (settings.synthetic_dataset_dir / "expected-results.json").read_text(encoding="utf-8")
        )
    }

    orchestrator = _build_orchestrator()
    dev_results: list[dict[str, Any]] = []
    syn001_decision: DecisionOutput | None = None

    for claim in syn_claims:
        res = await orchestrator.run(claim, policy=policies[claim.policy_id], clauses=clauses)
        assert res.decision is not None
        exp = expected_syn[claim.claim_id]
        if claim.claim_id == "CLM-SYN-001":
            syn001_decision = res.decision
        dev_results.append(
            {
                "claim_id": claim.claim_id,
                "expected_decision": exp["coverage_decision"],
                "predicted_decision": res.decision.decision.value,
                "expected_route": exp["route"],
                "predicted_route": res.decision.route.value,
                "expected_fraud_risk": exp["fraud_risk"],
                "predicted_fraud_risk": res.decision.fraud_risk.value,
                "eligible_amount_eur": res.decision.eligible_amount_eur,
                "citations": res.decision.citations,
                "passed": (
                    res.decision.decision.value == exp["coverage_decision"]
                    and res.decision.route.value == exp["route"]
                    and res.decision.fraud_risk.value == exp["fraud_risk"]
                    and all(c in res.decision.citations for c in exp["required_citations"])
                ),
            }
        )

    demo_claim = load_claim_file(settings.sample_claim_dir / "claim.json")
    demo_res = await orchestrator.run(
        demo_claim,
        policy=policies["POL-SYN-AUTO-001"],
        clauses=clauses,
    )
    assert demo_res.decision is not None
    dev_results.append(
        {
            "claim_id": demo_claim.claim_id,
            "expected_decision": "covered",
            "predicted_decision": demo_res.decision.decision.value,
            "expected_route": "automatic",
            "predicted_route": demo_res.decision.route.value,
            "expected_fraud_risk": "low",
            "predicted_fraud_risk": demo_res.decision.fraud_risk.value,
            "eligible_amount_eur": demo_res.decision.eligible_amount_eur,
            "citations": demo_res.decision.citations,
            "passed": demo_res.decision.eligible_amount_eur == 1550.0,
        }
    )

    assert syn001_decision is not None
    example_decision = build_example_decision_payload(syn001_decision)

    with tempfile.TemporaryDirectory() as tmp_root:
        tmp_path = Path(tmp_root)
        holdout_cases = build_holdout_dataset(tmp_path / "holdout")
        holdout_results: list[PipelineResult] = []
        latencies_ms: list[float] = []

        for case in holdout_cases:
            t0 = time.perf_counter()
            res = await orchestrator.run(case.claim, policy=case.policy, clauses=clauses)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            holdout_results.append(res)
            latencies_ms.append(elapsed_ms)

        perturbations = await _run_perturbation_checks(
            sample_dir=settings.sample_claim_dir,
            clauses=clauses,
            policy=policies["POL-SYN-AUTO-001"],
            tmp_dir=tmp_path / "perturbations",
        )

    report = compute_evaluation_report(
        cases=holdout_cases,
        results=holdout_results,
        latencies_ms=latencies_ms,
        clauses=clauses,
        dev_synthetic_results=dev_results,
        perturbations=perturbations,
    )

    if write_files:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "example-decision.json").write_text(
            json.dumps(example_decision, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        (output_dir / "evaluation-report.json").write_text(
            json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return example_decision, report


def run_evaluation_suite(
    *,
    output_dir: Path | None = None,
    write_files: bool = True,
) -> tuple[dict[str, Any], EvaluationReport]:
    """Point d'entrée synchrone du banc d'évaluation complet."""
    resolved_out = output_dir or get_settings().results_dir
    return asyncio.run(_run_evaluation_async(output_dir=resolved_out, write_files=write_files))


def main() -> None:
    example_decision, report = run_evaluation_suite(write_files=True)
    dr = report.decision_and_routing
    fr = report.fraud
    ex = report.extraction_and_evidences
    op = report.exploitation

    print("=== VeriClaim Holdout Evaluation Summary ===")
    print(f"Example decision exported : {example_decision['claim_id']} -> {example_decision['decision']} ({example_decision['eligible_amount_eur']} EUR)")
    print(f"Holdout cases             : {dr.total_cases}")
    print(f"Decision accuracy         : {dr.decision_accuracy:.2%}")
    print(f"Route accuracy            : {dr.route_accuracy:.2%}")
    print(f"Invalid citation rate     : {dr.invalid_citation_decision_rate:.2%} ({dr.decisions_without_valid_citation} invalid)")
    print(f"Fraud P / R / F1          : {fr.precision:.2%} / {fr.recall:.2%} / {fr.f1:.2%} (TP={fr.confusion_matrix.tp}, FP={fr.confusion_matrix.fp}, TN={fr.confusion_matrix.tn}, FN={fr.confusion_matrix.fn})")
    print(f"Field exact match         : {ex.overall_field_exact_match:.2%}")
    print(f"Latency avg / p95         : {op.avg_latency_ms:.2f} ms / {op.p95_latency_ms:.2f} ms")
    print(f"Perturbations passed      : {sum(1 for p in report.perturbations if p.passed)}/{len(report.perturbations)}")


if __name__ == "__main__":
    main()
