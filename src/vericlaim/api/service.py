"""Service applicatif VeriClaim reliant orchestrateur, évaluation et persistance (Carte 12)."""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.agents.arbiter import BlindArbiter
from vericlaim.agents.audio_agent import AudioAgent
from vericlaim.agents.consistency import ConsistencyAuditorAgent
from vericlaim.agents.contract_rag import ContractRAGAgent, load_contract_clauses, load_policies
from vericlaim.agents.doc_agent import DocAgent
from vericlaim.agents.form_agent import FormAgent
from vericlaim.agents.fraud_agent import ExplainableFraudAgent
from vericlaim.agents.image_agent import ImageAgent
from vericlaim.agents.letter_agent import ClaimLetterAgent
from vericlaim.config import Settings, get_settings
from vericlaim.evaluation.perturbations import PerturbationType, apply_perturbation_to_claim_dir
from vericlaim.evaluation.runner import run_evaluation_suite
from vericlaim.ingestion.loaders import load_claim_file, load_claims_batch
from vericlaim.orchestrator.pipeline import VeriClaimOrchestrator
from vericlaim.schemas.claim import ClaimInput, ContractClause, PolicyInput
from vericlaim.schemas.decision import CoverageDecision, PipelineResult
from vericlaim.storage.repository import (
    ClaimRepository,
    SQLiteClaimRepository,
    StorageError,
    get_repository,
)

logger = logging.getLogger(__name__)


class ReviewDecisionRequest(BaseModel):
    """Corps de requête pour statuer sur un dossier en file de revue humaine."""

    model_config = ConfigDict(extra="forbid")

    review_status: str = Field(..., pattern=r"^(approved|rejected|need_more_docs)$")
    reviewer_name: str = Field(..., min_length=1)
    reviewer_comment: str = ""
    final_decision: CoverageDecision | None = None
    final_amount_eur: float | None = Field(default=None, ge=0.0)


class EvaluateClaimRequest(BaseModel):
    """Corps optionnel pour exécuter l'évaluation (normal ou cas perturbé)."""

    model_config = ConfigDict(extra="forbid")

    perturbation: PerturbationType | None = None


class VeriClaimService:
    """Façade métier déterministe exposée par l'API FastAPI."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        repository: ClaimRepository | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repository = repository or get_repository(self.settings)
        self._fallback_sqlite: SQLiteClaimRepository | None = None

    def _get_active_repo(self) -> ClaimRepository:
        return self.repository

    def _switch_to_sqlite_fallback(self, reason: Exception) -> ClaimRepository:
        logger.warning("Bascule persistance vers SQLite local suite a erreur Supabase: %s", reason)
        if self._fallback_sqlite is None:
            self._fallback_sqlite = SQLiteClaimRepository(
                self.settings.project_root / "data" / "cache" / "vericlaim.db"
            )
        self.repository = self._fallback_sqlite
        return self.repository

    def _load_catalog(
        self,
    ) -> tuple[dict[str, ClaimInput], dict[str, PolicyInput], list[ContractClause]]:
        clauses = load_contract_clauses(
            self.settings.synthetic_dataset_dir / "contracts" / "auto-policy-synthetic.md"
        )
        policies = load_policies(self.settings.synthetic_dataset_dir / "policies.json")
        demo_claim = load_claim_file(self.settings.sample_claim_dir / "claim.json")
        syn_claims = load_claims_batch(self.settings.synthetic_dataset_dir / "claims.json")

        claims_map: dict[str, ClaimInput] = {demo_claim.claim_id: demo_claim}
        for claim in syn_claims:
            if claim.policy is None and claim.policy_id in policies:
                claim = claim.model_copy(update={"policy": policies[claim.policy_id]})
            claims_map[claim.claim_id] = claim
        return claims_map, policies, clauses

    def _build_orchestrator(self) -> VeriClaimOrchestrator:
        return VeriClaimOrchestrator(
            specialists=[FormAgent(), DocAgent(), ImageAgent(enable_vlm=False), AudioAgent()],
            contract_agent=ContractRAGAgent(),
            consistency_agent=ConsistencyAuditorAgent(),
            fraud_agent=ExplainableFraudAgent(),
            arbiter_agent=BlindArbiter(),
            letter_agent=ClaimLetterAgent(),
        )

    def _materialize_perturbed_claim(
        self,
        claim: ClaimInput,
        perturbation: PerturbationType,
        tmp_dir: Path,
    ) -> ClaimInput:
        if claim.claim_id == "CLM-DEMO-001":
            return apply_perturbation_to_claim_dir(
                self.settings.sample_claim_dir,
                tmp_dir / claim.claim_id,
                perturbation,
            ).claim

        case_dir = tmp_dir / claim.claim_id
        case_dir.mkdir(parents=True, exist_ok=True)
        local_attachments: list[dict[str, str]] = []
        for att in claim.attachments:
            src = att.resolved_path
            if src.exists() and src.is_file():
                dst = case_dir / src.name
                shutil.copy2(src, dst)
                local_attachments.append({"type": att.file_type.value, "path": src.name})

        payload = {
            "claim_id": claim.claim_id,
            "domain": claim.domain,
            "declared_at": claim.declared_at,
            "incident": {
                "date": claim.incident_date,
                "type": claim.incident_type,
                "location": claim.incident_location or "Synthetique",
                "description": claim.incident_description,
                "estimated_amount_eur": claim.estimated_amount_eur,
            },
            "policy": claim.policy.model_dump(mode="json")
            if claim.policy
            else {"policy_id": claim.policy_id},
            "attachments": local_attachments,
        }
        (case_dir / "claim.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

        if perturbation == PerturbationType.DELETED_ATTACHMENT and local_attachments:
            target = case_dir / local_attachments[-1]["path"]
            if target.exists():
                target.unlink()
        elif perturbation == PerturbationType.MODIFIED_DATE_CONTRADICTION:
            est = case_dir / "repair-estimate.txt"
            if est.exists():
                updated = est.read_text(encoding="utf-8").replace(
                    "Date du devis: 2026-11-18",
                    "Date du devis: 2025-01-01",
                )
                est.write_text(updated, encoding="utf-8")
        elif perturbation == PerturbationType.CORRUPTED_ATTACHMENT and local_attachments:
            target = case_dir / local_attachments[-1]["path"]
            target.write_bytes(b"\x00\xff\x00\xfeCORRUPTED_BINARY_STREAM\x00\x01")

        return load_claim_file(case_dir / "claim.json")

    def _persist_run(
        self,
        claim: ClaimInput,
        result: PipelineResult,
    ) -> dict[str, Any] | None:
        repo = self._get_active_repo()
        for attempt in range(2):
            try:
                status = (
                    result.decision.route.value
                    if result.decision is not None
                    else result.status
                )
                err_state = result.error_codes[0].value if result.error_codes else None
                repo.upsert_claim(
                    {
                        "claim_id": claim.claim_id,
                        "policy_id": claim.policy_id,
                        "domain": claim.domain,
                        "status": status,
                        "error_state": err_state,
                        "input_payload": {
                            "incident_date": claim.incident_date,
                            "incident_type": claim.incident_type,
                            "incident_description": claim.incident_description,
                            "estimated_amount_eur": claim.estimated_amount_eur,
                            "attachments": [att.raw_path for att in claim.attachments],
                        },
                    }
                )

                ev_store_row: dict[str, Any] | None = None
                if result.evidence_store is not None:
                    ev_store_row = repo.save_evidence_store(
                        claim.claim_id,
                        result.evidence_store.to_contract_dict(),
                        is_valid=True,
                    )

                decision_row: dict[str, Any] | None = None
                review_row: dict[str, Any] | None = None
                if result.decision is not None:
                    dec = result.decision
                    decision_row = repo.save_decision(
                        {
                            "claim_id": dec.claim_id,
                            "evidence_store_id": ev_store_row.get("id")
                            if ev_store_row
                            else None,
                            "decision": dec.decision.value,
                            "route": dec.route.value,
                            "eligible_amount_eur": dec.eligible_amount_eur,
                            "fraud_score": dec.fraud_score,
                            "fraud_signals": dec.fraud_signals,
                            "citations": dec.citations,
                            "citations_valid": True,
                            "regeneration_count": dec.regeneration_count,
                            "confidence": dec.confidence,
                            "needs_human_review": dec.needs_human_review,
                            "explanation": dec.explanation,
                            "letter_draft": dec.letter_draft.body if dec.letter_draft else None,
                        }
                    )

                    if dec.needs_human_review:
                        queue_type = (
                            "fraud_review"
                            if dec.route.value == "fraud_review"
                            else "human_review"
                        )
                        existing_pending = [
                            r
                            for r in repo.list_human_reviews(
                                review_status="pending",
                                queue_type=queue_type,
                            )
                            if r.get("claim_id") == claim.claim_id
                        ]
                        if existing_pending:
                            review_row = existing_pending[0]
                        else:
                            review_row = repo.enqueue_human_review(
                                {
                                    "claim_id": claim.claim_id,
                                    "decision_id": decision_row.get("id")
                                    if decision_row
                                    else None,
                                    "queue_type": queue_type,
                                    "review_status": "pending",
                                    "reviewer_comment": dec.explanation,
                                }
                            )

                for tel in result.telemetry:
                    repo.log_agent_run(
                        {
                            "claim_id": claim.claim_id,
                            "agent_name": tel.agent_name,
                            "status": tel.status,
                            "error_code": tel.error_code.value if tel.error_code else None,
                            "latency_ms": tel.latency_ms,
                            "estimated_cost_usd": tel.estimated_cost_usd,
                            "metadata": tel.metadata,
                        }
                    )
                return review_row
            except StorageError as exc:
                if attempt == 0 and repo.backend_name == "supabase":
                    repo = self._switch_to_sqlite_fallback(exc)
                    continue
                raise
        return None

    def health(self) -> dict[str, Any]:
        repo = self._get_active_repo()
        db_status = "ok"
        try:
            repo.healthcheck()
        except StorageError as exc:
            db_status = f"degraded ({exc})"
        return {
            "status": "ok",
            "service": "vericlaim-api",
            "storage_backend": repo.backend_name,
            "storage_status": db_status,
            "has_llm": self.settings.has_llm,
        }

    def list_catalog_claims(self) -> list[dict[str, Any]]:
        claims_map, _, _ = self._load_catalog()
        persisted_by_id: dict[str, dict[str, Any]] = {}
        try:
            for row in self._get_active_repo().list_claims(limit=100):
                persisted_by_id[row["claim_id"]] = row
        except StorageError:
            pass

        items: list[dict[str, Any]] = []
        for cid, claim in claims_map.items():
            persisted = persisted_by_id.get(cid)
            items.append(
                {
                    "claim_id": cid,
                    "policy_id": claim.policy_id,
                    "domain": claim.domain,
                    "incident_date": claim.incident_date,
                    "incident_type": claim.incident_type,
                    "incident_description": claim.incident_description,
                    "estimated_amount_eur": claim.estimated_amount_eur,
                    "deductible_eur": claim.policy.deductible_eur if claim.policy else 0.0,
                    "attachments": [
                        {
                            "path": att.raw_path,
                            "type": att.file_type.value,
                            "exists": att.exists,
                        }
                        for att in claim.attachments
                    ],
                    "status": persisted["status"] if persisted else "not_evaluated",
                    "updated_at": persisted["updated_at"] if persisted else None,
                }
            )
        return items

    def get_claim_detail(self, claim_id: str) -> dict[str, Any]:
        claims_map, _, _ = self._load_catalog()
        if claim_id not in claims_map:
            raise KeyError(claim_id)
        claim = claims_map[claim_id]
        repo = self._get_active_repo()
        try:
            persisted_claim = repo.get_claim(claim_id)
            ev_store = repo.get_latest_evidence_store(claim_id)
            decision = repo.get_latest_decision(claim_id)
            runs = repo.list_agent_runs(claim_id=claim_id, limit=50)
        except StorageError:
            persisted_claim = None
            ev_store = None
            decision = None
            runs = []

        return {
            "claim": {
                "claim_id": claim.claim_id,
                "policy_id": claim.policy_id,
                "domain": claim.domain,
                "incident_date": claim.incident_date,
                "incident_type": claim.incident_type,
                "incident_description": claim.incident_description,
                "estimated_amount_eur": claim.estimated_amount_eur,
                "policy": claim.policy.model_dump(mode="json") if claim.policy else None,
                "attachments": [
                    {"path": a.raw_path, "type": a.file_type.value, "exists": a.exists}
                    for a in claim.attachments
                ],
                "persisted": persisted_claim,
            },
            "evidence_store": ev_store["payload"] if ev_store else None,
            "decision": decision,
            "telemetry": runs,
        }

    async def evaluate_claim(
        self,
        claim_id: str,
        *,
        perturbation: PerturbationType | None = None,
    ) -> dict[str, Any]:
        claims_map, policies, clauses = self._load_catalog()
        if claim_id not in claims_map:
            raise KeyError(claim_id)

        base_claim = claims_map[claim_id]
        orchestrator = self._build_orchestrator()

        if perturbation is not None:
            with tempfile.TemporaryDirectory() as tmp_root:
                target_claim = self._materialize_perturbed_claim(
                    base_claim, perturbation, Path(tmp_root)
                )
                policy = target_claim.policy or policies.get(target_claim.policy_id)
                result = await orchestrator.run(target_claim, policy=policy, clauses=clauses)
        else:
            target_claim = base_claim
            policy = target_claim.policy or policies.get(target_claim.policy_id)
            result = await orchestrator.run(target_claim, policy=policy, clauses=clauses)

        review_row = self._persist_run(target_claim, result)

        # Regroupement des preuves par modalité pour la démonstration 5 étapes
        specialist_outputs: dict[str, list[dict[str, Any]]] = {
            "form": [],
            "pdf": [],
            "image": [],
            "contract": [],
            "audio": [],
        }
        if result.evidence_store is not None:
            for ev in result.evidence_store.evidences:
                specialist_outputs.setdefault(ev.source_type.value, []).append(
                    ev.model_dump(mode="json")
                )

        return {
            "claim_id": target_claim.claim_id,
            "status": result.status,
            "perturbation_applied": perturbation.value if perturbation else None,
            "storage_backend": self._get_active_repo().backend_name,
            "claim": {
                "claim_id": target_claim.claim_id,
                "policy_id": target_claim.policy_id,
                "domain": target_claim.domain,
                "incident_date": target_claim.incident_date,
                "incident_type": target_claim.incident_type,
                "incident_description": target_claim.incident_description,
                "estimated_amount_eur": target_claim.estimated_amount_eur,
                "policy": policy.model_dump(mode="json") if policy else None,
                "attachments": [
                    {"path": a.raw_path, "type": a.file_type.value, "exists": a.exists}
                    for a in target_claim.attachments
                ],
                "ingestion_issues": [i.model_dump(mode="json") for i in target_claim.issues],
            },
            "specialist_outputs": specialist_outputs,
            "evidence_store": (
                result.evidence_store.to_contract_dict() if result.evidence_store else None
            ),
            "decision": result.decision.model_dump(mode="json") if result.decision else None,
            "error_codes": [c.value for c in result.error_codes],
            "telemetry": [t.model_dump(mode="json") for t in result.telemetry],
            "review_item": review_row,
        }

    def list_reviews(
        self,
        *,
        review_status: str | None = "pending",
        queue_type: str | None = None,
    ) -> list[dict[str, Any]]:
        repo = self._get_active_repo()
        try:
            reviews = repo.list_human_reviews(
                review_status=review_status,
                queue_type=queue_type,
                limit=100,
            )
            enriched: list[dict[str, Any]] = []
            for row in reviews:
                latest_dec = repo.get_latest_decision(row["claim_id"])
                enriched.append(
                    {
                        **row,
                        "fraud_score": latest_dec["fraud_score"] if latest_dec else 0.0,
                        "citations": latest_dec["citations"] if latest_dec else [],
                        "explanation": latest_dec["explanation"] if latest_dec else row.get("reviewer_comment", ""),
                    }
                )
            return enriched
        except StorageError as exc:
            self._switch_to_sqlite_fallback(exc)
            return self.repository.list_human_reviews(
                review_status=review_status,
                queue_type=queue_type,
                limit=100,
            )

    def decide_review(self, review_id: str, payload: ReviewDecisionRequest) -> dict[str, Any]:
        repo = self._get_active_repo()
        updated = repo.resolve_human_review(
            review_id,
            review_status=payload.review_status,
            reviewer_name=payload.reviewer_name,
            reviewer_comment=payload.reviewer_comment,
            final_decision=payload.final_decision.value if payload.final_decision else None,
            final_amount_eur=payload.final_amount_eur,
        )
        claim_record = repo.get_claim(updated["claim_id"])
        if claim_record:
            repo.upsert_claim(
                {
                    **claim_record,
                    "status": f"reviewed_{payload.review_status}",
                }
            )
        return updated

    def get_metrics(self) -> dict[str, Any]:
        report_path = self.settings.results_dir / "evaluation-report.json"
        if report_path.is_file():
            report_data = json.loads(report_path.read_text(encoding="utf-8"))
        else:
            _, report = run_evaluation_suite(write_files=False)
            report_data = report.model_dump(mode="json")

        repo = self._get_active_repo()
        try:
            persisted_claims = repo.list_claims(limit=100)
            pending_reviews = repo.list_human_reviews(review_status="pending", limit=100)
            agent_runs = repo.list_agent_runs(limit=200)
        except StorageError:
            persisted_claims = []
            pending_reviews = []
            agent_runs = []

        return {
            "report": report_data,
            "live_storage": {
                "backend": repo.backend_name,
                "persisted_claims_count": len(persisted_claims),
                "pending_reviews_count": len(pending_reviews),
                "logged_agent_runs_count": len(agent_runs),
            },
        }
