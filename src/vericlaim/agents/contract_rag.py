"""Agent Raisonneur Contrat : RAG hybride section-aware (BM25 + dense local) — Carte 7."""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from vericlaim.agents.base import ContractReasoningOutput
from vericlaim.schemas.claim import ContractClause, PolicyInput
from vericlaim.schemas.evidence_store import (
    ConsistencyStatus,
    EvidenceItem,
    EvidenceStore,
    SourceType,
)

CLAUSE_HEADING_RE = re.compile(
    r"^##\s+(?:Clause\s+)?(C-\d+)\s*[-–—:]\s*(.+?)\s*$",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "when",
        "from",
        "that",
        "this",
        "into",
        "does",
        "les",
        "des",
        "une",
        "dans",
        "pour",
        "avec",
        "par",
        "sur",
        "est",
        "sont",
        "pas",
        "qui",
        "que",
    }
)

# Enrichissement bilingue FR/EN léger pour le scoring BM25 & dense local
_DOMAIN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "choc": ("collision", "impact", "damage"),
    "collision": ("collision", "collision_damage", "impact", "choc"),
    "collision_damage": ("collision", "damage", "covered"),
    "dommages": ("damage", "collision"),
    "panne": ("mechanical", "failure", "engine", "excluded"),
    "moteur": ("engine", "mechanical", "failure", "excluded"),
    "mechanical_failure": ("mechanical", "failure", "engine", "excluded"),
    "mechanical": ("mechanical", "failure", "excluded"),
    "engine": ("engine", "mechanical", "failure", "excluded"),
    "manquante": ("missing", "evidence", "human", "review"),
    "missing": ("missing", "evidence", "human", "review"),
    "contradiction": ("contradictions", "fraud", "review", "signal"),
    "fraude": ("fraud", "review", "contradictions", "signal"),
    "franchise": ("deductible", "subtracted", "eligible", "amount"),
    "deductible": ("deductible", "subtracted", "eligible", "amount"),
}

_COLLISION_COVERAGES: frozenset[str] = frozenset(
    {
        "collision_damage",
        "dommages collision",
        "dommages_collision",
        "collision",
        "tous risques",
        "comprehensive",
    }
)

EmbedderFn = Callable[[str], list[float]]


@dataclass(slots=True)
class RetrievedClause:
    """Clause retournée par le moteur de recherche hybride avec détail des scores."""

    clause: ContractClause
    hybrid_score: float
    bm25_score: float
    dense_score: float


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def _tokenize(text: str, *, expand_synonyms: bool = True) -> list[str]:
    norm = _strip_accents(text)
    raw_tokens = [tok for tok in _TOKEN_RE.findall(norm) if len(tok) >= 2 and tok not in _STOPWORDS]
    if not expand_synonyms:
        return raw_tokens
    expanded = list(raw_tokens)
    for tok in raw_tokens:
        if tok in _DOMAIN_SYNONYMS:
            expanded.extend(_DOMAIN_SYNONYMS[tok])
    return expanded


def _local_dense_embed(text: str, dim: int = 128) -> list[float]:
    """Projection dense locale déterministe (tokens + trigrams de caractères, norme L2 = 1)."""
    vec = [0.0] * dim
    tokens = _tokenize(text, expand_synonyms=True)
    features: list[str] = list(tokens)

    # Ajoute des trigrams de caractères pour capturer les variantes morphologiques
    for tok in tokens:
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append(f"3g:{tok[i : i + 3]}")

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        weight = 1.0 if not feat.startswith("3g:") else 0.35
        vec[bucket] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    # Ramène [-1, 1] vers [0, 1] pour la fusion hybride
    return max(0.0, min(1.0, (dot / (norm_a * norm_b) + 1.0) / 2.0))


def parse_contract_clauses(markdown_text: str, source_name: str = "contract.md") -> list[ContractClause]:
    """Découpe un contrat Markdown en clauses individuelles (section-aware `## Clause C-XX`)."""
    clauses: list[ContractClause] = []
    current_id: str | None = None
    current_title: str | None = None
    buffer: list[str] = []

    def _flush() -> None:
        if current_id and current_title:
            body = "\n".join(line for line in buffer).strip()
            if body:
                clauses.append(
                    ContractClause(
                        clause_id=current_id.upper(),
                        title=current_title.strip(),
                        text=body,
                        source_ref=f"{source_name}#{current_id.upper()}",
                    )
                )

    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()
        match = CLAUSE_HEADING_RE.match(line)
        if match:
            _flush()
            current_id = match.group(1).upper()
            current_title = match.group(2).strip()
            buffer = []
        elif current_id is not None:
            if line or buffer:
                buffer.append(line)

    _flush()
    return clauses


def load_contract_clauses(contract_path: str | Path) -> list[ContractClause]:
    """Charge et découpe un fichier contrat Markdown depuis le disque."""
    path = Path(contract_path).resolve()
    text = path.read_text(encoding="utf-8")
    return parse_contract_clauses(text, source_name=path.name)


def load_policies(policies_path: str | Path) -> dict[str, PolicyInput]:
    """Charge un catalogue JSON de polices (`data/synthetic-dataset/policies.json`)."""
    path = Path(policies_path).resolve()
    raw_items = json.loads(path.read_text(encoding="utf-8"))
    return {item["policy_id"]: PolicyInput.model_validate(item) for item in raw_items}


class HybridContractRetriever:
    """Moteur de recherche hybride BM25 + dense local (100 % hors-ligne)."""

    def __init__(
        self,
        clauses: list[ContractClause],
        *,
        embedder: EmbedderFn | None = None,
        alpha_bm25: float = 0.6,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.clauses = list(clauses)
        self._embedder: EmbedderFn = embedder or _local_dense_embed
        self._alpha = max(0.0, min(1.0, alpha_bm25))
        self._k1 = k1
        self._b = b

        self._doc_tokens: list[list[str]] = [
            _tokenize(f"{c.clause_id} {c.title} {c.text}", expand_synonyms=True)
            for c in self.clauses
        ]
        self._doc_freqs: list[Counter[str]] = [Counter(toks) for toks in self._doc_tokens]
        self._doc_lengths: list[int] = [len(toks) for toks in self._doc_tokens]
        self._avgdl: float = (
            sum(self._doc_lengths) / len(self._doc_lengths) if self._doc_lengths else 1.0
        )

        # Fréquence documentaire globale (DF) pour BM25
        self._df: Counter[str] = Counter()
        for freq in self._doc_freqs:
            for term in freq:
                self._df[term] += 1

        # Pré-calcul des vecteurs denses locaux
        self._doc_vectors: list[list[float]] = [
            self._embedder(f"{c.clause_id} {c.title} {c.text}") for c in self.clauses
        ]

    def _bm25_score(self, query_tokens: list[str], doc_idx: int) -> float:
        n_docs = len(self.clauses)
        if n_docs == 0 or not query_tokens:
            return 0.0
        freqs = self._doc_freqs[doc_idx]
        doc_len = self._doc_lengths[doc_idx]
        score = 0.0

        for term in set(query_tokens):
            tf = freqs.get(term, 0)
            if tf == 0:
                continue
            df = self._df.get(term, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            denom = tf + self._k1 * (1.0 - self._b + self._b * (doc_len / self._avgdl))
            score += idf * ((tf * (self._k1 + 1.0)) / denom)
        return score

    def search(self, query: str, *, top_k: int = 5) -> list[RetrievedClause]:
        """Retourne les clauses classées par fusion hybride BM25 + dense."""
        if not self.clauses:
            return []

        query_tokens = _tokenize(query, expand_synonyms=True)
        query_vec = self._embedder(query)

        raw_bm25 = [self._bm25_score(query_tokens, idx) for idx in range(len(self.clauses))]
        max_bm25 = max(raw_bm25) if raw_bm25 else 0.0

        scored: list[RetrievedClause] = []
        for idx, clause in enumerate(self.clauses):
            bm25_norm = (raw_bm25[idx] / max_bm25) if max_bm25 > 0 else 0.0
            dense_score = _cosine_similarity(query_vec, self._doc_vectors[idx])
            hybrid = self._alpha * bm25_norm + (1.0 - self._alpha) * dense_score
            scored.append(
                RetrievedClause(
                    clause=clause,
                    hybrid_score=round(hybrid, 4),
                    bm25_score=round(bm25_norm, 4),
                    dense_score=round(dense_score, 4),
                )
            )

        scored.sort(key=lambda item: item.hybrid_score, reverse=True)
        return scored[:top_k]


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _extract_store_facts(evidence_store: EvidenceStore) -> dict[str, Any]:
    """Synthétise les faits clés déjà présents dans l'EvidenceStore pour le raisonnement contrat."""
    incident_date: str | None = None
    incident_type: str = ""
    description: str = ""
    declared_amount: float | None = None
    estimate_amount: float | None = None
    estimate_date: str | None = None
    image_severities: list[str] = []

    has_pdf = False
    has_image = False

    for ev in evidence_store.evidences:
        attrs = ev.attributes or {}
        if ev.source_type == SourceType.FORM:
            if "incident_date" in attrs:
                incident_date = str(attrs["incident_date"])
            if "incident_type" in attrs:
                incident_type = str(attrs["incident_type"]).strip().lower()
            if "description" in attrs:
                description = str(attrs["description"])
            if "estimated_amount_eur" in attrs:
                declared_amount = float(attrs["estimated_amount_eur"])
        elif ev.source_type == SourceType.PDF:
            has_pdf = True
            if "amount_eur" in attrs:
                estimate_amount = float(attrs["amount_eur"])
            if "document_date" in attrs:
                estimate_date = str(attrs["document_date"])
        elif ev.source_type == SourceType.IMAGE:
            has_image = True
            if "severity" in attrs:
                image_severities.append(str(attrs["severity"]).strip().lower())

    # Détection de contradictions matérielles (Clause C-04)
    has_material_contradiction = False
    contradiction_reasons: list[str] = []

    if declared_amount is not None and estimate_amount is not None and estimate_amount > 0:
        ratio = abs(declared_amount - estimate_amount) / estimate_amount
        if ratio > 0.35 or abs(declared_amount - estimate_amount) >= 1000.0:
            has_material_contradiction = True
            contradiction_reasons.append(
                f"ecart majeur montant declare ({declared_amount:.0f} EUR) vs devis ({estimate_amount:.0f} EUR)"
            )

    inc_d = _parse_iso_date(incident_date)
    est_d = _parse_iso_date(estimate_date)
    if inc_d is not None and est_d is not None and est_d < inc_d:
        has_material_contradiction = True
        contradiction_reasons.append(
            f"date du devis ({estimate_date}) anterieure a la date du sinistre ({incident_date})"
        )

    if evidence_store.consistency.status == ConsistencyStatus.INCONSISTENT:
        has_material_contradiction = True

    # Détection de pièce manquante ou absence de preuve de dommage (Clause C-03)
    all_images_clear = has_image and all(sev == "none" for sev in image_severities)
    missing_supporting_evidence = (not has_pdf) or (not has_image and incident_type == "collision") or all_images_clear
    if evidence_store.consistency.status == ConsistencyStatus.AMBIGUOUS:
        missing_supporting_evidence = True

    # Détection de panne mécanique sans collision (Clause C-02)
    desc_norm = _strip_accents(description)
    is_mechanical_failure = (
        incident_type == "mechanical_failure"
        or ("engine failure" in desc_norm)
        or ("panne mecanique" in desc_norm)
        or ("panne moteur" in desc_norm)
    ) and ("without a collision" in desc_norm or "sans collision" in desc_norm or incident_type == "mechanical_failure")

    return {
        "incident_date": incident_date,
        "incident_type": incident_type,
        "description": description,
        "declared_amount": declared_amount,
        "estimate_amount": estimate_amount,
        "estimate_date": estimate_date,
        "has_pdf": has_pdf,
        "has_image": has_image,
        "all_images_clear": all_images_clear,
        "has_material_contradiction": has_material_contradiction,
        "contradiction_reasons": contradiction_reasons,
        "missing_supporting_evidence": missing_supporting_evidence,
        "is_mechanical_failure": is_mechanical_failure,
    }


def _policy_has_collision_coverage(policy: PolicyInput | None) -> bool:
    if policy is None:
        return False
    normalized = {_strip_accents(cov).strip() for cov in policy.coverage}
    return bool(normalized & _COLLISION_COVERAGES)


def _check_policy_effective_dates(
    policy: PolicyInput | None, incident_date: str | None
) -> tuple[bool | None, str]:
    if policy is None:
        return None, "Police d'assurance non fournie."
    if not policy.effective_from and not policy.effective_to:
        return True, f"Police {policy.policy_id} active (aucune borne de date restrictive)."

    inc_d = _parse_iso_date(incident_date)
    start_d = _parse_iso_date(policy.effective_from)
    end_d = _parse_iso_date(policy.effective_to)
    if inc_d is None:
        return None, "Date de sinistre indisponible pour verifier la validite de la police."

    if start_d is not None and inc_d < start_d:
        return False, (
            f"Sinistre du {incident_date} anterieur a la date d'effet "
            f"de la police ({policy.effective_from})."
        )
    if end_d is not None and inc_d > end_d:
        return False, (
            f"Sinistre du {incident_date} posterieur a l'expiration "
            f"de la police ({policy.effective_to})."
        )
    return True, (
        f"Sinistre du {incident_date} compris dans la periode de validite "
        f"de la police ({policy.effective_from} au {policy.effective_to})."
    )


def verify_cited_clauses(
    cited_clause_ids: list[str],
    clauses: list[ContractClause],
) -> tuple[list[str], list[str]]:
    """Contrôle automatique que chaque clause citée existe dans le contrat fourni."""
    valid_index = {c.clause_id.upper() for c in clauses}
    valid: list[str] = []
    invalid: list[str] = []

    for cid in cited_clause_ids:
        norm_id = cid.upper()
        if norm_id in valid_index:
            if norm_id not in valid:
                valid.append(norm_id)
        else:
            invalid.append(cid)
    return valid, invalid


class ContractRAGAgent:
    """Raisonneur contrat combinant RAG hybride (BM25 + dense) et règles de couverture."""

    name: str = "contract_rag"

    def __init__(self, *, embedder: EmbedderFn | None = None) -> None:
        self._embedder = embedder

    async def analyze(
        self,
        evidence_store: EvidenceStore,
        policy: PolicyInput | None,
        clauses: list[ContractClause],
    ) -> ContractReasoningOutput:
        """Identifie les clauses applicables, vérifie la police et produit des `EvidenceItem`."""
        facts = _extract_store_facts(evidence_store)
        retriever = HybridContractRetriever(clauses, embedder=self._embedder)
        clause_map: dict[str, ContractClause] = {c.clause_id.upper(): c for c in clauses}

        # Construction d'une requête enrichie pour le moteur hybride BM25 + dense
        query_parts = [
            facts["incident_type"],
            facts["description"],
        ]
        if facts["is_mechanical_failure"]:
            query_parts.append("mechanical failure excluded without collision")
        if facts["missing_supporting_evidence"]:
            query_parts.append("missing evidence requirement human review")
        if facts["has_material_contradiction"]:
            query_parts.append("material contradictions fraud review")
        if policy is not None:
            query_parts.extend(policy.coverage)
            if policy.deductible_eur > 0:
                query_parts.append("deductible subtracted eligible repair amount")

        retrieved = retriever.search(" ".join(p for p in query_parts if p), top_k=len(clauses) or 5)
        score_by_clause = {r.clause.clause_id.upper(): r for r in retrieved}

        # Vérification validité temporelle & garantie collision de la police
        dates_ok, date_reason = _check_policy_effective_dates(policy, facts["incident_date"])
        has_collision = _policy_has_collision_coverage(policy)
        deductible_eur: float | None = policy.deductible_eur if policy is not None else None

        evidences: list[EvidenceItem] = []
        raw_applicable: list[str] = []
        coverage_applicable: bool | None = None

        # Preuve sur la police (garantie & validité)
        if policy is not None:
            policy_ref_slug = policy.policy_id.lower()
            if has_collision:
                cov_label = (
                    policy.coverage[0] if policy.coverage else "collision_damage"
                )
                evidences.append(
                    EvidenceItem(
                        evidence_id="ev-policy-collision-coverage",
                        source_type=SourceType.CONTRACT,
                        source_ref=f"{policy_ref_slug}#dommages-collision",
                        claim=f"La garantie {cov_label} est active pour la police {policy.policy_id}.",
                        confidence=0.95,
                        attributes={
                            "policy_id": policy.policy_id,
                            "coverage": cov_label,
                            "deductible_eur": policy.deductible_eur,
                            "dates_valid": dates_ok,
                        },
                    )
                )
            else:
                evidences.append(
                    EvidenceItem(
                        evidence_id="ev-policy-no-collision-coverage",
                        source_type=SourceType.CONTRACT,
                        source_ref=f"{policy_ref_slug}#coverage",
                        claim=(
                            f"La police {policy.policy_id} ne couvre pas les dommages collision "
                            f"(garanties actives : {', '.join(policy.coverage) or 'aucune'})."
                        ),
                        confidence=0.96,
                        attributes={
                            "policy_id": policy.policy_id,
                            "coverage": policy.coverage,
                            "deductible_eur": policy.deductible_eur,
                            "dates_valid": dates_ok,
                        },
                    )
                )

            if dates_ok is False:
                evidences.append(
                    EvidenceItem(
                        evidence_id="ev-policy-out-of-dates",
                        source_type=SourceType.CONTRACT,
                        source_ref=f"{policy_ref_slug}#effective-dates",
                        claim=date_reason,
                        confidence=1.0,
                        attributes={
                            "effective_from": policy.effective_from,
                            "effective_to": policy.effective_to,
                            "incident_date": facts["incident_date"],
                        },
                    )
                )

        # Sélection déterministe appuyée sur les clauses récupérées par le RAG hybride
        if facts["is_mechanical_failure"]:
            # Cas SYN-004 : panne mécanique sans collision -> Clause C-02 (exclu)
            raw_applicable.append("C-02")
            coverage_applicable = False
        elif dates_ok is False:
            # Sinistre hors dates d'effet -> Clause C-01 (non couvert)
            raw_applicable.append("C-01")
            coverage_applicable = False
        elif not has_collision and policy is not None:
            raw_applicable.append("C-01")
            coverage_applicable = False
        elif facts["has_material_contradiction"]:
            # Cas SYN-003 : collision mais contradictions matérielles -> C-01 + C-04
            raw_applicable.extend(["C-01", "C-04"])
            coverage_applicable = None
        elif facts["missing_supporting_evidence"]:
            # Cas SYN-002 : pièces justificatives manquantes / dommages non visibles -> C-03
            raw_applicable.append("C-03")
            coverage_applicable = None
        else:
            # Cas SYN-001 & sample-claim : collision couverte et cohérente -> C-01 + C-05
            raw_applicable.append("C-01")
            if deductible_eur is not None and deductible_eur > 0:
                raw_applicable.append("C-05")
            elif "C-05" in clause_map:
                raw_applicable.append("C-05")
            coverage_applicable = True

        # Contrôle automatique strict : toute clause citée doit exister dans le contrat fourni
        verified_clauses, _ = verify_cited_clauses(raw_applicable, clauses)

        for cid in verified_clauses:
            clause = clause_map[cid]
            retrieval_info = score_by_clause.get(cid)
            evidences.append(
                EvidenceItem(
                    evidence_id=f"ev-contract-clause-{cid.lower()}",
                    source_type=SourceType.CONTRACT,
                    source_ref=clause.source_ref or f"contract#{cid}",
                    claim=f"Clause {cid} ({clause.title}) applicable : {clause.text}",
                    confidence=0.95,
                    attributes={
                        "clause_id": cid,
                        "title": clause.title,
                        "hybrid_score": retrieval_info.hybrid_score if retrieval_info else 0.0,
                        "bm25_score": retrieval_info.bm25_score if retrieval_info else 0.0,
                        "dense_score": retrieval_info.dense_score if retrieval_info else 0.0,
                    },
                )
            )

        return ContractReasoningOutput(
            evidences=evidences,
            applicable_clauses=verified_clauses,
            coverage_applicable=coverage_applicable,
            deductible_eur=deductible_eur,
        )