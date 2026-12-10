"""Tests unitaires et d'intégration de la persistance (Supabase/SQLite) et de l'API FastAPI (Carte 12)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from vericlaim.api.dependencies import get_vericlaim_service
from vericlaim.api.main import create_app
from vericlaim.api.service import VeriClaimService
from vericlaim.config import get_settings
from vericlaim.storage.repository import (
    SQLiteClaimRepository,
    SupabaseClaimRepository,
)


def test_sqlite_repository_full_lifecycle(tmp_path: Path) -> None:
    repo = SQLiteClaimRepository(tmp_path / "test.db")
    assert repo.healthcheck()["status"] == "ok"

    repo.upsert_claim(
        {
            "claim_id": "CLM-SQL-001",
            "policy_id": "POL-001",
            "domain": "auto",
            "status": "human_review",
            "input_payload": {"amount": 4200},
        }
    )
    fetched = repo.get_claim("CLM-SQL-001")
    assert fetched is not None
    assert fetched["input_payload"]["amount"] == 4200

    ev1 = repo.save_evidence_store(
        "CLM-SQL-001",
        {
            "claim_id": "CLM-SQL-001",
            "domain": "auto",
            "evidences": [],
            "fraud": {"score": 0.1, "signals": []},
            "consistency": {"status": "consistent", "issues": []},
        },
    )
    ev2 = repo.save_evidence_store(
        "CLM-SQL-001",
        {
            "claim_id": "CLM-SQL-001",
            "domain": "auto",
            "evidences": [],
            "fraud": {"score": 0.2, "signals": []},
            "consistency": {"status": "ambiguous", "issues": ["missing pdf"]},
        },
    )
    assert ev1["version"] == 1
    assert ev2["version"] == 2
    latest_ev = repo.get_latest_evidence_store("CLM-SQL-001")
    assert latest_ev is not None and latest_ev["version"] == 2

    dec = repo.save_decision(
        {
            "claim_id": "CLM-SQL-001",
            "evidence_store_id": ev2["id"],
            "decision": "undetermined",
            "route": "human_review",
            "fraud_score": 0.2,
            "citations": ["C-03"],
            "needs_human_review": True,
            "explanation": "Devis manquant",
        }
    )
    review = repo.enqueue_human_review(
        {
            "claim_id": "CLM-SQL-001",
            "decision_id": dec["id"],
            "queue_type": "human_review",
        }
    )
    assert len(repo.list_human_reviews(review_status="pending")) == 1

    resolved = repo.resolve_human_review(
        review["id"],
        review_status="approved",
        reviewer_name="Youssef",
        reviewer_comment="Devis recu en main propre",
        final_decision="covered",
        final_amount_eur=3900.0,
    )
    assert resolved["review_status"] == "approved"
    assert resolved["final_amount_eur"] == 3900.0
    assert len(repo.list_human_reviews(review_status="pending")) == 0

    repo.log_agent_run(
        {
            "claim_id": "CLM-SQL-001",
            "agent_name": "form_agent",
            "status": "ok",
            "latency_ms": 1.25,
        }
    )
    assert len(repo.list_agent_runs("CLM-SQL-001")) == 1


def test_supabase_repository_headers_for_publishable_vs_legacy_keys() -> None:
    captured_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(dict(request.headers))
        if request.method == "POST" and request.url.path.endswith("/claims"):
            return httpx.Response(200, json=[json.loads(request.content.decode("utf-8"))])
        return httpx.Response(200, json=[])

    transport = httpx.MockTransport(handler)
    pub_repo = SupabaseClaimRepository(
        "https://example.supabase.co",
        "sb_publishable_demo_key",
        transport=transport,
    )
    pub_repo.healthcheck()
    pub_repo.upsert_claim({"claim_id": "CLM-1", "policy_id": "POL-1"})
    assert captured_headers[0]["apikey"] == "sb_publishable_demo_key"
    assert "authorization" not in captured_headers[0]
    assert "resolution=merge-duplicates" in captured_headers[1]["prefer"]

    legacy_repo = SupabaseClaimRepository(
        "https://example.supabase.co",
        "eyJlegacy_jwt_key",
        transport=transport,
    )
    legacy_repo.healthcheck()
    assert captured_headers[2]["authorization"] == "Bearer eyJlegacy_jwt_key"


def test_fastapi_endpoints_end_to_end(tmp_path: Path) -> None:
    repo = SQLiteClaimRepository(tmp_path / "api_test.db")
    svc = VeriClaimService(settings=get_settings(), repository=repo)
    app = create_app()
    app.dependency_overrides[get_vericlaim_service] = lambda: svc

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["storage_backend"] == "sqlite"

        catalog = client.get("/api/v1/claims")
        assert catalog.status_code == 200
        ids = {item["claim_id"] for item in catalog.json()["items"]}
        assert {"CLM-DEMO-001", "CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"} <= ids

        # 1. Cas nominal CLM-SYN-001 -> covered / 1550 EUR
        r1 = client.post("/api/v1/claims/CLM-SYN-001/evaluate", json={})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["decision"]["decision"] == "covered"
        assert b1["decision"]["eligible_amount_eur"] == 1550.0
        assert b1["review_item"] is None

        # 2. Cas revue humaine CLM-SYN-002 & revue fraude CLM-SYN-003
        r2 = client.post("/api/v1/claims/CLM-SYN-002/evaluate")
        assert r2.status_code == 200
        assert r2.json()["decision"]["route"] == "human_review"
        assert r2.json()["review_item"] is not None

        r3 = client.post("/api/v1/claims/CLM-SYN-003/evaluate")
        assert r3.status_code == 200
        assert r3.json()["decision"]["route"] == "fraud_review"

        # 3. Cas perturbé : fichier corrompu sur CLM-DEMO-001
        r_pert = client.post(
            "/api/v1/claims/CLM-DEMO-001/evaluate",
            json={"perturbation": "corrupted_attachment"},
        )
        assert r_pert.status_code == 200
        assert "low_quality" in r_pert.json()["error_codes"]
        assert r_pert.json()["decision"]["needs_human_review"] is True

        # 4. File de revue humaine + résolution gestionnaire
        reviews_res = client.get("/api/v1/reviews?status=pending")
        assert reviews_res.status_code == 200
        reviews = reviews_res.json()["items"]
        assert len(reviews) >= 2

        target_review = next(r for r in reviews if r["claim_id"] == "CLM-SYN-002")
        decide_res = client.post(
            f"/api/v1/reviews/{target_review['id']}/decide",
            json={
                "review_status": "need_more_docs",
                "reviewer_name": "Youssef",
                "reviewer_comment": "En attente du devis signe",
                "final_decision": "undetermined",
            },
        )
        assert decide_res.status_code == 200
        assert decide_res.json()["item"]["review_status"] == "need_more_docs"

        # 5. Métriques Holdout + stockage live
        metrics_res = client.get("/api/v1/metrics")
        assert metrics_res.status_code == 200
        m_body = metrics_res.json()
        assert m_body["report"]["decision_and_routing"]["total_cases"] == 24
        assert m_body["live_storage"]["persisted_claims_count"] >= 4
