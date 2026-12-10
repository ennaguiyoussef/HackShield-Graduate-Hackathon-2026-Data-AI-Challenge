"""Tests unitaires pour ContractRAGAgent — RAG hybride + citations C-01..C-05 (Carte 7)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from vericlaim.agents.contract_rag import (
    ContractRAGAgent,
    HybridContractRetriever,
    load_contract_clauses,
    load_policies,
    verify_cited_clauses,
)
from vericlaim.agents.doc_agent import DocAgent
from vericlaim.agents.form_agent import FormAgent
from vericlaim.agents.image_agent import ImageAgent
from vericlaim.ingestion.loaders import load_claims_batch
from vericlaim.schemas.claim import ContractClause, PolicyInput
from vericlaim.schemas.evidence_store import EvidenceItem, EvidenceStore, SourceType

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic-dataset"
CONTRACT_PATH = SYNTHETIC_DIR / "contracts" / "auto-policy-synthetic.md"
POLICIES_PATH = SYNTHETIC_DIR / "policies.json"
CLAIMS_PATH = SYNTHETIC_DIR / "claims.json"
EXPECTED_PATH = SYNTHETIC_DIR / "expected-results.json"


def _build_store_for_claim(claim) -> EvidenceStore:
    evidences = []
    for agent in (FormAgent(), DocAgent(), ImageAgent(enable_vlm=False)):
        out = asyncio.run(agent.extract(claim))
        evidences.extend(out.evidences)
    return EvidenceStore(claim_id=claim.claim_id, evidences=evidences)


def test_section_aware_parsing_extracts_c01_to_c05() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    ids = [c.clause_id for c in clauses]
    assert ids == ["C-01", "C-02", "C-03", "C-04", "C-05"]
    assert all(c.source_ref and c.source_ref.startswith("auto-policy-synthetic.md#C-") for c in clauses)


def test_hybrid_bm25_and_dense_retriever_works_locally() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    retriever = HybridContractRetriever(clauses)

    # Requête panne mécanique -> C-02 en top 1
    res_mech = retriever.search("engine mechanical failure without collision", top_k=2)
    assert res_mech[0].clause.clause_id == "C-02"
    assert res_mech[0].bm25_score > 0.0
    assert res_mech[0].dense_score > 0.0

    # Requête franchise -> C-05 en top 1
    res_ded = retriever.search("franchise deductible subtracted repair amount", top_k=2)
    assert res_ded[0].clause.clause_id == "C-05"

    # Requête contradiction / fraude -> C-04 en top 1
    res_fraud = retriever.search("material contradictions estimate date fraud review", top_k=2)
    assert res_fraud[0].clause.clause_id == "C-04"


def test_contract_rag_matches_all_four_synthetic_required_citations() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    policies = load_policies(POLICIES_PATH)
    claims = load_claims_batch(CLAIMS_PATH)
    expected = {
        item["claim_id"]: item
        for item in json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    }

    agent = ContractRAGAgent()

    for claim in claims:
        store = _build_store_for_claim(claim)
        policy = policies[claim.policy_id]
        out = asyncio.run(agent.analyze(store, policy, clauses))

        exp = expected[claim.claim_id]
        assert out.applicable_clauses == exp["required_citations"], (
            f"{claim.claim_id}: attendu {exp['required_citations']}, obtenu {out.applicable_clauses}"
        )

        # Vérifie la décision de couverture contractuelle attendue
        if exp["coverage_decision"] == "covered":
            assert out.coverage_applicable is True
            assert out.deductible_eur == policy.deductible_eur
        elif exp["coverage_decision"] == "not_covered":
            assert out.coverage_applicable is False
        else:
            assert out.coverage_applicable is None

        # Vérifie que les preuves contractuelles produites sont valides dans l'EvidenceStore
        merged_store = EvidenceStore(
            claim_id=claim.claim_id,
            evidences=store.evidences + out.evidences,
        )
        assert len(merged_store.by_source_type(SourceType.CONTRACT)) >= len(out.applicable_clauses)


def test_policy_out_of_effective_dates_is_not_covered() -> None:
    clauses = load_contract_clauses(CONTRACT_PATH)
    expired_policy = PolicyInput(
        policy_id="POL-EXPIRED",
        product="auto-standard",
        effective_from="2025-01-01",
        effective_to="2025-12-31",
        coverage=["collision_damage"],
        deductible_eur=300,
    )
    store = EvidenceStore(
        claim_id="CLM-EXPIRED-001",
        evidences=[
            EvidenceItem(
                evidence_id="ev-form-incident-date",
                source_type=SourceType.FORM,
                source_ref="claim.json#/incident/date",
                claim="Date sinistre 2026-11-17.",
                confidence=1.0,
                attributes={"incident_date": "2026-11-17"},
            ),
            EvidenceItem(
                evidence_id="ev-form-incident-type",
                source_type=SourceType.FORM,
                source_ref="claim.json#/incident/type",
                claim="Collision.",
                confidence=1.0,
                attributes={"incident_type": "collision"},
            ),
        ],
    )

    out = asyncio.run(ContractRAGAgent().analyze(store, expired_policy, clauses))
    assert out.coverage_applicable is False
    assert out.applicable_clauses == ["C-01"]
    assert any(ev.evidence_id == "ev-policy-out-of-dates" for ev in out.evidences)


def test_verify_cited_clauses_rejects_hallucinated_clauses() -> None:
    clauses = [
        ContractClause(clause_id="C-01", title="Collision", text="Covered."),
        ContractClause(clause_id="C-05", title="Deductible", text="Subtracted."),
    ]
    valid, invalid = verify_cited_clauses(["C-01", "C-99", "C-05", "C-FAKE"], clauses)
    assert valid == ["C-01", "C-05"]
    assert invalid == ["C-99", "C-FAKE"]