"""Persistance commune Supabase (PostgREST) & fallback SQLite local (Carte 12)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpx

from vericlaim.config import Settings, get_settings


class StorageError(RuntimeError):
    """Erreur générique de persistance (Supabase ou SQLite)."""


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@runtime_checkable
class ClaimRepository(Protocol):
    """Contrat de persistance aligné sur `sql/supabase_schema.sql`."""

    backend_name: str

    def healthcheck(self) -> dict[str, Any]:
        """Retourne l'état de connectivité du backend."""

    def upsert_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        """Enregistre ou met à jour un dossier de sinistre."""

    def get_claim(self, claim_id: str) -> dict[str, Any] | None:
        """Récupère un dossier de sinistre par son identifiant."""

    def list_claims(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """Liste les dossiers de sinistres triés par mise à jour récente."""

    def save_evidence_store(
        self,
        claim_id: str,
        store_payload: dict[str, Any],
        *,
        is_valid: bool = True,
        version: int | None = None,
    ) -> dict[str, Any]:
        """Persiste une version validée de l'EvidenceStore."""

    def get_latest_evidence_store(self, claim_id: str) -> dict[str, Any] | None:
        """Retourne le dernier EvidenceStore persisté pour un dossier."""

    def save_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        """Persiste une décision d'arbitrage et le projet de lettre."""

    def get_latest_decision(self, claim_id: str) -> dict[str, Any] | None:
        """Retourne la dernière décision enregistrée pour un dossier."""

    def enqueue_human_review(self, review: dict[str, Any]) -> dict[str, Any]:
        """Ajoute un élément dans la file de revue humaine ou fraude."""

    def list_human_reviews(
        self,
        review_status: str | None = "pending",
        queue_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Liste les dossiers en file de revue humaine ou fraude."""

    def resolve_human_review(
        self,
        review_id: str,
        *,
        review_status: str,
        reviewer_name: str,
        reviewer_comment: str = "",
        final_decision: str | None = None,
        final_amount_eur: float | None = None,
    ) -> dict[str, Any]:
        """Enregistre la décision du gestionnaire humain sur un élément de revue."""

    def log_agent_run(self, telemetry: dict[str, Any]) -> dict[str, Any]:
        """Enregistre la télémétrie d'exécution (latence, statut, coût)."""

    def list_agent_runs(self, claim_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        """Liste les exécutions d'agents enregistrées."""


class SupabaseClaimRepository:
    """Connecteur Supabase REST (PostgREST) compatible clés `sb_publishable_` et JWT legacy."""

    backend_name: str = "supabase"

    def __init__(
        self,
        url: str,
        api_key: str,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        clean_url = url.strip().rstrip("/")
        clean_key = api_key.strip()
        if not clean_url.startswith(("http://", "https://")):
            raise StorageError("SUPABASE_URL invalide.")
        if not clean_key:
            raise StorageError("SUPABASE_ANON_KEY manquante.")

        self._rest_url = f"{clean_url}/rest/v1"
        self._api_key = clean_key
        self._timeout = timeout_seconds
        self._transport = transport

    def _headers(self, *, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        # Les nouvelles clés sb_publishable_/sb_secret_ ne sont pas des JWT :
        # les envoyer dans Authorization: Bearer déclenche un 401 sur Supabase.
        if not self._api_key.startswith("sb_"):
            headers["Authorization"] = f"Bearer {self._api_key}"
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> Any:
        url = f"{self._rest_url}/{path.lstrip('/')}"
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=self._headers(prefer=prefer),
                )
        except httpx.HTTPError as exc:
            raise StorageError(f"Erreur reseau Supabase ({method} {path}): {exc}") from exc

        if response.status_code >= 400:
            raise StorageError(
                f"Erreur HTTP Supabase {response.status_code} ({method} {path}): {response.text[:300]}"
            )
        if not response.content:
            return None
        return response.json()

    def healthcheck(self) -> dict[str, Any]:
        self._request("GET", "")
        return {"backend": self.backend_name, "status": "ok"}

    def upsert_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        now = _utc_now_iso()
        payload = {
            "claim_id": claim["claim_id"],
            "policy_id": claim.get("policy_id"),
            "domain": claim.get("domain", "auto"),
            "status": claim.get("status", "received"),
            "error_state": claim.get("error_state"),
            "input_payload": claim.get("input_payload", {}),
            "updated_at": claim.get("updated_at") or now,
        }
        rows = self._request(
            "POST",
            "claims",
            params={"on_conflict": "claim_id"},
            json_body=payload,
            prefer="resolution=merge-duplicates,return=representation",
        )
        return rows[0] if isinstance(rows, list) and rows else payload

    def get_claim(self, claim_id: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "claims",
            params={"claim_id": f"eq.{claim_id}", "limit": 1},
        )
        return rows[0] if rows else None

    def list_claims(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"order": "updated_at.desc", "limit": limit}
        if status:
            params["status"] = f"eq.{status}"
        return self._request("GET", "claims", params=params) or []

    def save_evidence_store(
        self,
        claim_id: str,
        store_payload: dict[str, Any],
        *,
        is_valid: bool = True,
        version: int | None = None,
    ) -> dict[str, Any]:
        if version is None:
            latest = self.get_latest_evidence_store(claim_id)
            version = (int(latest["version"]) + 1) if latest else 1

        consistency = store_payload.get("consistency") or {}
        fraud = store_payload.get("fraud") or {}
        payload = {
            "claim_id": claim_id,
            "version": version,
            "payload": store_payload,
            "is_valid": is_valid,
            "consistency_status": str(consistency.get("status", "consistent")),
            "fraud_score": float(fraud.get("score", 0.0)),
        }
        rows = self._request(
            "POST",
            "evidence_stores",
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0] if isinstance(rows, list) and rows else payload

    def get_latest_evidence_store(self, claim_id: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "evidence_stores",
            params={"claim_id": f"eq.{claim_id}", "order": "version.desc", "limit": 1},
        )
        return rows[0] if rows else None

    def save_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "claim_id": decision["claim_id"],
            "evidence_store_id": decision.get("evidence_store_id"),
            "decision": decision["decision"],
            "route": decision["route"],
            "eligible_amount_eur": decision.get("eligible_amount_eur"),
            "fraud_score": float(decision.get("fraud_score", 0.0)),
            "fraud_signals": decision.get("fraud_signals", []),
            "citations": decision.get("citations", []),
            "citations_valid": bool(decision.get("citations_valid", True)),
            "regeneration_count": int(decision.get("regeneration_count", 0)),
            "confidence": float(decision.get("confidence", 0.0)),
            "needs_human_review": bool(decision.get("needs_human_review", False)),
            "explanation": decision.get("explanation", ""),
            "letter_draft": decision.get("letter_draft"),
        }
        rows = self._request(
            "POST",
            "decisions",
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0] if isinstance(rows, list) and rows else payload

    def get_latest_decision(self, claim_id: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "decisions",
            params={"claim_id": f"eq.{claim_id}", "order": "created_at.desc", "limit": 1},
        )
        return rows[0] if rows else None

    def enqueue_human_review(self, review: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "claim_id": review["claim_id"],
            "decision_id": review.get("decision_id"),
            "queue_type": review["queue_type"],
            "review_status": review.get("review_status", "pending"),
            "reviewer_name": review.get("reviewer_name"),
            "reviewer_comment": review.get("reviewer_comment", ""),
            "final_decision": review.get("final_decision"),
            "final_amount_eur": review.get("final_amount_eur"),
        }
        rows = self._request(
            "POST",
            "human_reviews",
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0] if isinstance(rows, list) and rows else payload

    def list_human_reviews(
        self,
        review_status: str | None = "pending",
        queue_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"order": "created_at.desc", "limit": limit}
        if review_status and review_status != "all":
            params["review_status"] = f"eq.{review_status}"
        if queue_type:
            params["queue_type"] = f"eq.{queue_type}"
        return self._request("GET", "human_reviews", params=params) or []

    def resolve_human_review(
        self,
        review_id: str,
        *,
        review_status: str,
        reviewer_name: str,
        reviewer_comment: str = "",
        final_decision: str | None = None,
        final_amount_eur: float | None = None,
    ) -> dict[str, Any]:
        payload = {
            "review_status": review_status,
            "reviewer_name": reviewer_name,
            "reviewer_comment": reviewer_comment,
            "final_decision": final_decision,
            "final_amount_eur": final_amount_eur,
            "reviewed_at": _utc_now_iso(),
        }
        rows = self._request(
            "PATCH",
            "human_reviews",
            params={"id": f"eq.{review_id}"},
            json_body=payload,
            prefer="return=representation",
        )
        if not rows:
            raise StorageError(f"Revue introuvable : {review_id}")
        return rows[0]

    def log_agent_run(self, telemetry: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "claim_id": telemetry["claim_id"],
            "agent_name": telemetry["agent_name"],
            "status": telemetry["status"],
            "error_code": telemetry.get("error_code"),
            "latency_ms": float(telemetry.get("latency_ms", 0.0)),
            "estimated_cost_usd": float(telemetry.get("estimated_cost_usd", 0.0)),
            "metadata": telemetry.get("metadata", {}),
        }
        rows = self._request(
            "POST",
            "agent_runs",
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0] if isinstance(rows, list) and rows else payload

    def list_agent_runs(self, claim_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"order": "created_at.desc", "limit": limit}
        if claim_id:
            params["claim_id"] = f"eq.{claim_id}"
        return self._request("GET", "agent_runs", params=params) or []


class SQLiteClaimRepository:
    """Fallback local SQLite autonome (zéro configuration externe requise)."""

    backend_name: str = "sqlite"

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS claims (
                    claim_id TEXT PRIMARY KEY,
                    policy_id TEXT,
                    domain TEXT NOT NULL DEFAULT 'auto',
                    status TEXT NOT NULL DEFAULT 'received',
                    error_state TEXT,
                    input_payload TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS evidence_stores (
                    id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
                    version INTEGER NOT NULL DEFAULT 1,
                    payload TEXT NOT NULL,
                    is_valid INTEGER NOT NULL DEFAULT 1,
                    consistency_status TEXT NOT NULL DEFAULT 'consistent',
                    fraud_score REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL,
                    UNIQUE (claim_id, version)
                );
                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
                    evidence_store_id TEXT REFERENCES evidence_stores(id) ON DELETE SET NULL,
                    decision TEXT NOT NULL,
                    route TEXT NOT NULL,
                    eligible_amount_eur REAL,
                    fraud_score REAL NOT NULL DEFAULT 0.0,
                    fraud_signals TEXT NOT NULL DEFAULT '[]',
                    citations TEXT NOT NULL DEFAULT '[]',
                    citations_valid INTEGER NOT NULL DEFAULT 1,
                    regeneration_count INTEGER NOT NULL DEFAULT 0,
                    confidence REAL NOT NULL DEFAULT 0.0,
                    needs_human_review INTEGER NOT NULL DEFAULT 0,
                    explanation TEXT NOT NULL DEFAULT '',
                    letter_draft TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS human_reviews (
                    id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
                    decision_id TEXT REFERENCES decisions(id) ON DELETE SET NULL,
                    queue_type TEXT NOT NULL,
                    review_status TEXT NOT NULL DEFAULT 'pending',
                    reviewer_name TEXT,
                    reviewer_comment TEXT NOT NULL DEFAULT '',
                    final_decision TEXT,
                    final_amount_eur REAL,
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS agent_runs (
                    id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
                    agent_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_code TEXT,
                    latency_ms REAL NOT NULL DEFAULT 0.0,
                    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                    metadata TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )

    def healthcheck(self) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute("SELECT 1;").fetchone()
        return {"backend": self.backend_name, "status": "ok", "db_path": str(self.db_path)}

    def upsert_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        now = _utc_now_iso()
        existing = self.get_claim(claim["claim_id"])
        created_at = existing["created_at"] if existing else now
        updated_at = claim.get("updated_at") or now
        input_payload = claim.get("input_payload", {})
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO claims (claim_id, policy_id, domain, status, error_state, input_payload, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(claim_id) DO UPDATE SET
                    policy_id=excluded.policy_id,
                    domain=excluded.domain,
                    status=excluded.status,
                    error_state=excluded.error_state,
                    input_payload=excluded.input_payload,
                    updated_at=excluded.updated_at
                """,
                (
                    claim["claim_id"],
                    claim.get("policy_id"),
                    claim.get("domain", "auto"),
                    claim.get("status", "received"),
                    claim.get("error_state"),
                    json.dumps(input_payload),
                    created_at,
                    updated_at,
                ),
            )
        return self.get_claim(claim["claim_id"]) or {}

    def get_claim(self, claim_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id = ? LIMIT 1", (claim_id,)
            ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["input_payload"] = json.loads(data["input_payload"] or "{}")
        return data

    def list_claims(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        query = "SELECT * FROM claims"
        params: list[Any] = []
        if status:
            query += " WHERE status = ?"
            params.append(status)
        query += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["input_payload"] = json.loads(item["input_payload"] or "{}")
            results.append(item)
        return results

    def save_evidence_store(
        self,
        claim_id: str,
        store_payload: dict[str, Any],
        *,
        is_valid: bool = True,
        version: int | None = None,
    ) -> dict[str, Any]:
        if version is None:
            latest = self.get_latest_evidence_store(claim_id)
            version = (int(latest["version"]) + 1) if latest else 1
        row_id = str(uuid.uuid4())
        now = _utc_now_iso()
        consistency = store_payload.get("consistency") or {}
        fraud = store_payload.get("fraud") or {}
        consistency_status = str(consistency.get("status", "consistent"))
        fraud_score = float(fraud.get("score", 0.0))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO evidence_stores (id, claim_id, version, payload, is_valid, consistency_status, fraud_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_id,
                    claim_id,
                    version,
                    json.dumps(store_payload),
                    1 if is_valid else 0,
                    consistency_status,
                    fraud_score,
                    now,
                ),
            )
        return {
            "id": row_id,
            "claim_id": claim_id,
            "version": version,
            "payload": store_payload,
            "is_valid": is_valid,
            "consistency_status": consistency_status,
            "fraud_score": fraud_score,
            "created_at": now,
        }

    def get_latest_evidence_store(self, claim_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM evidence_stores WHERE claim_id = ? ORDER BY version DESC LIMIT 1",
                (claim_id,),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["payload"] = json.loads(item["payload"])
        item["is_valid"] = bool(item["is_valid"])
        return item

    def save_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        row_id = str(uuid.uuid4())
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decisions (
                    id, claim_id, evidence_store_id, decision, route, eligible_amount_eur,
                    fraud_score, fraud_signals, citations, citations_valid, regeneration_count,
                    confidence, needs_human_review, explanation, letter_draft, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_id,
                    decision["claim_id"],
                    decision.get("evidence_store_id"),
                    decision["decision"],
                    decision["route"],
                    decision.get("eligible_amount_eur"),
                    float(decision.get("fraud_score", 0.0)),
                    json.dumps(decision.get("fraud_signals", [])),
                    json.dumps(decision.get("citations", [])),
                    1 if decision.get("citations_valid", True) else 0,
                    int(decision.get("regeneration_count", 0)),
                    float(decision.get("confidence", 0.0)),
                    1 if decision.get("needs_human_review", False) else 0,
                    decision.get("explanation", ""),
                    decision.get("letter_draft"),
                    now,
                ),
            )
        return {
            "id": row_id,
            **decision,
            "created_at": now,
        }

    def get_latest_decision(self, claim_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decisions WHERE claim_id = ? ORDER BY created_at DESC LIMIT 1",
                (claim_id,),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["fraud_signals"] = json.loads(item["fraud_signals"] or "[]")
        item["citations"] = json.loads(item["citations"] or "[]")
        item["citations_valid"] = bool(item["citations_valid"])
        item["needs_human_review"] = bool(item["needs_human_review"])
        return item

    def enqueue_human_review(self, review: dict[str, Any]) -> dict[str, Any]:
        row_id = str(uuid.uuid4())
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO human_reviews (
                    id, claim_id, decision_id, queue_type, review_status,
                    reviewer_name, reviewer_comment, final_decision, final_amount_eur, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_id,
                    review["claim_id"],
                    review.get("decision_id"),
                    review["queue_type"],
                    review.get("review_status", "pending"),
                    review.get("reviewer_name"),
                    review.get("reviewer_comment", ""),
                    review.get("final_decision"),
                    review.get("final_amount_eur"),
                    now,
                ),
            )
        return {"id": row_id, **review, "review_status": review.get("review_status", "pending"), "created_at": now, "reviewed_at": None}

    def list_human_reviews(
        self,
        review_status: str | None = "pending",
        queue_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if review_status and review_status != "all":
            clauses.append("review_status = ?")
            params.append(review_status)
        if queue_type:
            clauses.append("queue_type = ?")
            params.append(queue_type)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM human_reviews {where_sql} ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def resolve_human_review(
        self,
        review_id: str,
        *,
        review_status: str,
        reviewer_name: str,
        reviewer_comment: str = "",
        final_decision: str | None = None,
        final_amount_eur: float | None = None,
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE human_reviews
                SET review_status = ?, reviewer_name = ?, reviewer_comment = ?,
                    final_decision = ?, final_amount_eur = ?, reviewed_at = ?
                WHERE id = ?
                """,
                (
                    review_status,
                    reviewer_name,
                    reviewer_comment,
                    final_decision,
                    final_amount_eur,
                    now,
                    review_id,
                ),
            )
            if cur.rowcount == 0:
                raise StorageError(f"Revue introuvable : {review_id}")
            row = conn.execute(
                "SELECT * FROM human_reviews WHERE id = ? LIMIT 1", (review_id,)
            ).fetchone()
        assert row is not None
        return dict(row)

    def log_agent_run(self, telemetry: dict[str, Any]) -> dict[str, Any]:
        row_id = str(uuid.uuid4())
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (
                    id, claim_id, agent_name, status, error_code, latency_ms, estimated_cost_usd, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_id,
                    telemetry["claim_id"],
                    telemetry["agent_name"],
                    telemetry["status"],
                    telemetry.get("error_code"),
                    float(telemetry.get("latency_ms", 0.0)),
                    float(telemetry.get("estimated_cost_usd", 0.0)),
                    json.dumps(telemetry.get("metadata", {})),
                    now,
                ),
            )
        return {"id": row_id, **telemetry, "created_at": now}

    def list_agent_runs(self, claim_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        query = "SELECT * FROM agent_runs"
        params: list[Any] = []
        if claim_id:
            query += " WHERE claim_id = ?"
            params.append(claim_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["metadata"] = json.loads(item["metadata"] or "{}")
            out.append(item)
        return out


def get_repository(
    settings: Settings | None = None,
    *,
    force_sqlite_path: Path | None = None,
) -> ClaimRepository:
    """Retourne le repository Supabase si configuré, sinon le fallback SQLite local."""
    cfg = settings or get_settings()
    if force_sqlite_path is not None:
        return SQLiteClaimRepository(force_sqlite_path)
    if cfg.has_supabase:
        return SupabaseClaimRepository(cfg.supabase_url, cfg.supabase_anon_key)
    return SQLiteClaimRepository(cfg.project_root / "data" / "cache" / "vericlaim.db")
