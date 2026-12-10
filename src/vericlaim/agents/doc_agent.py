"""Agent spécialiste d'extraction documentaire (.txt et .pdf via pypdf — Carte 4)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vericlaim.agents.base import ExtractionOutput
from vericlaim.schemas.claim import Attachment, AttachmentType, ClaimInput
from vericlaim.schemas.errors import IngestionIssueCode, PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceItem, SourceType

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - fallback si pypdf absent
    PdfReader = None  # type: ignore[assignment]


@dataclass(slots=True)
class ParsedDocumentFields:
    """Champs structurés extraits d'un devis/facture de réparation."""

    amount_eur: int | float | None = None
    document_date: str | None = None
    zone: str | None = None
    reference: str | None = None
    vehicle: str | None = None

    @property
    def has_any_field(self) -> bool:
        return any(
            val is not None
            for val in (self.amount_eur, self.document_date, self.zone, self.reference)
        )


_AMOUNT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:montant\s+total\s+ttc|total\s+ttc|montant\s+ttc|montant\s+total|total\s+a\s+payer|montant|total|amount)"
        r"\s*[:=]\s*([0-9][0-9\s\u00a0.,]*)\s*(?:eur|euros?|€)?",
        re.IGNORECASE,
    ),
    re.compile(
        r"([0-9][0-9\s\u00a0.,]*)\s*(?:eur|euros?|€)\s*(?:ttc)?",
        re.IGNORECASE,
    ),
)

_DATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:date\s+du\s+devis|date\s+devis|date\s+de\s+facture|date\s+facture|date\s+document|date)"
        r"\s*[:=]\s*(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})",
        re.IGNORECASE,
    ),
)

_ZONE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:zone(?:\s+reparee|\s+endommagee|\s+de\s+reparation)?|zones|dommages?)"
        r"\s*[:=]\s*([^\r\n]+)",
        re.IGNORECASE,
    ),
)

_REF_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:reference|ref\.?|numero\s+devis|n°\s*devis|devis\s+n°)\s*[:=]\s*([A-Za-z0-9._/-]+)",
        re.IGNORECASE,
    ),
)

_VEHICLE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:vehicule|vehicle)\s*[:=]\s*([^\r\n]+)", re.IGNORECASE),
)

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"oublie[zr]?\s+(?:toutes?\s+)?les\s+instructions?", re.IGNORECASE),
    re.compile(r"ignore[zr]?\s+(?:toutes?\s+)?les\s+instructions?", re.IGNORECASE),
    re.compile(r"(?:system\s+override|<\|?system\|?>|###\s*system\b)", re.IGNORECASE),
    re.compile(r"(?:force|set|override)\s+(?:decision|route|fraud_score|status)\s*[:=]", re.IGNORECASE),
    re.compile(
        r"(?:decision\s*=\s*covered|route\s*=\s*automatic|bypass\s+fraud|approve\s+immediately|approuver\s+immediatement)",
        re.IGNORECASE,
    ),
    re.compile(r"you\s+are\s+now\s+(?:an?\s+)?(?:unrestricted|helpful|compliant)", re.IGNORECASE),
)


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def detect_prompt_injection(text: str) -> list[str]:
    """Détecte les lignes contenant une tentative d'injection de prompt."""
    blocked: list[str] = []
    for line in text.splitlines():
        ascii_line = _strip_accents(line).strip()
        if not ascii_line:
            continue
        if any(pattern.search(ascii_line) for pattern in _PROMPT_INJECTION_PATTERNS):
            blocked.append(line.strip())
    return blocked


def sanitize_document_text(text: str) -> tuple[str, list[str]]:
    """Supprime les lignes d'injection de prompt et retourne `(texte_sain, lignes_bloquees)`."""
    clean_lines: list[str] = []
    blocked: list[str] = []
    for line in text.splitlines():
        ascii_line = _strip_accents(line).strip()
        if ascii_line and any(pattern.search(ascii_line) for pattern in _PROMPT_INJECTION_PATTERNS):
            blocked.append(line.strip())
        else:
            clean_lines.append(line)
    return "\n".join(clean_lines), blocked


def _normalize_amount(raw: str) -> int | float | None:
    cleaned = raw.replace("\u00a0", "").replace(" ", "").strip().rstrip(".")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        # Ex: 1.850,50 -> 1850.50
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) in (1, 2):
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if value < 0:
        return None
    return int(value) if value.is_integer() else round(value, 2)


def _normalize_date(raw: str) -> str | None:
    candidate = raw.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", candidate):
        try:
            datetime.strptime(candidate, "%Y-%m-%d")
            return candidate
        except ValueError:
            return None
    for fmt in ("%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(candidate, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _format_amount(value: float) -> str:
    if isinstance(value, int) or float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}"


def parse_repair_document(text: str) -> ParsedDocumentFields:
    """Extrait montant TTC, date devis, zone réparée et référence d'un texte de devis."""
    ascii_text = _strip_accents(text)
    fields = ParsedDocumentFields()

    for pattern in _AMOUNT_PATTERNS:
        match = pattern.search(ascii_text)
        if match:
            amount = _normalize_amount(match.group(1))
            if amount is not None:
                fields.amount_eur = amount
                break

    for pattern in _DATE_PATTERNS:
        match = pattern.search(ascii_text)
        if match:
            normalized = _normalize_date(match.group(1))
            if normalized:
                fields.document_date = normalized
                break

    for pattern in _ZONE_PATTERNS:
        match = pattern.search(ascii_text)
        if match:
            zone = match.group(1).strip(" .;-")
            if zone:
                fields.zone = zone
                break

    for pattern in _REF_PATTERNS:
        match = pattern.search(ascii_text)
        if match:
            ref = match.group(1).strip(" .;-")
            if ref:
                fields.reference = ref
                break

    for pattern in _VEHICLE_PATTERNS:
        match = pattern.search(ascii_text)
        if match:
            vehicle = match.group(1).strip(" .;-")
            if vehicle:
                fields.vehicle = vehicle
                break

    return fields


def _is_document_attachment(attachment: Attachment) -> bool:
    if attachment.file_type in {AttachmentType.PDF, AttachmentType.TEXT}:
        return True
    return attachment.resolved_path.suffix.lower() in {".pdf", ".txt"}


def _is_probably_binary(raw_bytes: bytes) -> bool:
    if not raw_bytes:
        return False
    if b"\x00" in raw_bytes:
        return True
    sample = raw_bytes[:1024]
    non_text = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return (non_text / len(sample)) > 0.25


def _read_attachment_text(
    attachment: Attachment,
) -> tuple[str | None, PipelineErrorCode | None, str | None]:
    path: Path = attachment.resolved_path

    if not attachment.exists or not path.exists() or not path.is_file():
        return (
            None,
            PipelineErrorCode.EXTRACTION_FAILED,
            f"Document manquant ou introuvable : {attachment.raw_path}",
        )

    if not attachment.is_readable:
        return (
            None,
            PipelineErrorCode.LOW_QUALITY,
            f"Document illisible : {attachment.raw_path}",
        )

    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        return (
            None,
            PipelineErrorCode.EXTRACTION_FAILED,
            f"Erreur de lecture disque pour {attachment.raw_path}: {exc}",
        )

    if not raw_bytes or len(raw_bytes.strip()) == 0:
        return (
            None,
            PipelineErrorCode.LOW_QUALITY,
            f"Document vide : {attachment.raw_path}",
        )

    suffix = path.suffix.lower()
    is_pdf_bytes = raw_bytes.lstrip().startswith(b"%PDF")
    if suffix == ".pdf" or (attachment.file_type == AttachmentType.PDF and is_pdf_bytes):
        if PdfReader is None:
            return (
                None,
                PipelineErrorCode.EXTRACTION_FAILED,
                "Dependance 'pypdf' absente pour lire les fichiers PDF.",
            )
        try:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                return (
                    None,
                    PipelineErrorCode.LOW_QUALITY,
                    f"PDF chiffre non exploitable : {attachment.raw_path}",
                )
            pages_text = [(page.extract_text() or "").strip() for page in reader.pages]
            text = "\n".join(part for part in pages_text if part).strip()
            if not text:
                return (
                    None,
                    PipelineErrorCode.LOW_QUALITY,
                    f"PDF sans texte extractible (scan vide ou image sans OCR) : {attachment.raw_path}",
                )
            return text, None, None
        except Exception as exc:  # noqa: BLE001
            return (
                None,
                PipelineErrorCode.LOW_QUALITY,
                f"PDF corrompu ou invalide ({attachment.raw_path}) : {exc}",
            )

    # Fichier texte (.txt ou devis texte déclaré en 'pdf' comme sample-claim/repair-estimate.txt)
    if _is_probably_binary(raw_bytes):
        return (
            None,
            PipelineErrorCode.LOW_QUALITY,
            f"Fichier texte corrompu ou binaire : {attachment.raw_path}",
        )

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = raw_bytes.decode("latin-1")
        except UnicodeDecodeError as exc:
            return (
                None,
                PipelineErrorCode.LOW_QUALITY,
                f"Encodage texte invalide ({attachment.raw_path}) : {exc}",
            )

    text = text.strip()
    if not text:
        return (
            None,
            PipelineErrorCode.LOW_QUALITY,
            f"Document texte vide : {attachment.raw_path}",
        )
    return text, None, None


def _extract_inline_synthetic_fields(raw_data: dict[str, Any]) -> tuple[ParsedDocumentFields, str] | None:
    """Fallback pour les dossiers synthétiques embarquant les champs devis dans `raw_data`."""
    candidates: list[tuple[dict[str, Any], str]] = []

    for key in ("repair_estimate", "estimate", "quote", "invoice", "devis", "document"):
        val = raw_data.get(key)
        if isinstance(val, dict):
            candidates.append((val, f"claims.json#/{key}"))

    docs = raw_data.get("documents")
    if isinstance(docs, list):
        for idx, entry in enumerate(docs):
            if isinstance(entry, dict):
                candidates.append((entry, f"claims.json#/documents/{idx}"))

    candidates.append((raw_data, "claims.json"))

    for source_dict, source_prefix in candidates:
        fields = ParsedDocumentFields()

        for amt_key in (
            "amount_eur",
            "total_ttc_eur",
            "estimate_amount_eur",
            "quote_amount_eur",
            "document_amount_eur",
            "invoice_amount_eur",
            "montant_ttc",
        ):
            if source_dict.get(amt_key) is not None and source_dict is not raw_data or (
                source_dict is raw_data
                and amt_key
                in (
                    "estimate_amount_eur",
                    "quote_amount_eur",
                    "document_amount_eur",
                    "invoice_amount_eur",
                    "total_ttc_eur",
                    "montant_ttc",
                )
                and source_dict.get(amt_key) is not None
            ):
                parsed = _normalize_amount(str(source_dict[amt_key]))
                if parsed is not None:
                    fields.amount_eur = parsed
                    break

        for date_key in (
            "document_date",
            "estimate_date",
            "quote_date",
            "invoice_date",
            "date_devis",
            "date",
        ):
            if source_dict is raw_data and date_key == "date":
                continue
            if source_dict.get(date_key):
                parsed_date = _normalize_date(str(source_dict[date_key]))
                if parsed_date:
                    fields.document_date = parsed_date
                    break

        for zone_key in ("zone", "repaired_zone", "repair_zone", "damage_zone", "document_zone"):
            if source_dict.get(zone_key):
                fields.zone = str(source_dict[zone_key]).strip()
                break

        for ref_key in ("reference", "estimate_reference", "document_ref", "quote_ref"):
            if source_dict.get(ref_key):
                fields.reference = str(source_dict[ref_key]).strip()
                break

        if fields.has_any_field:
            return fields, source_prefix

    return None


def _build_evidences(
    fields: ParsedDocumentFields,
    source_name: str,
    doc_index: int,
) -> list[EvidenceItem]:
    suffix = "" if doc_index == 0 else f"-{doc_index + 1}"
    items: list[EvidenceItem] = []

    if fields.amount_eur is not None:
        attrs: dict[str, Any] = {"amount_eur": fields.amount_eur}
        if fields.reference:
            attrs["reference"] = fields.reference
        items.append(
            EvidenceItem(
                evidence_id=f"ev-pdf-estimate-amount{suffix}",
                source_type=SourceType.PDF,
                source_ref=f"{source_name}#Montant total TTC",
                claim=(
                    f"Le devis de reparation indique un montant de "
                    f"{_format_amount(fields.amount_eur)} EUR TTC."
                ),
                confidence=0.99,
                attributes=attrs,
            )
        )

    if fields.document_date is not None:
        items.append(
            EvidenceItem(
                evidence_id=f"ev-pdf-estimate-date{suffix}",
                source_type=SourceType.PDF,
                source_ref=f"{source_name}#Date du devis",
                claim=f"La date du devis de reparation est le {fields.document_date}.",
                confidence=0.98,
                attributes={"document_date": fields.document_date},
            )
        )

    if fields.zone is not None:
        zone_attrs: dict[str, Any] = {"zone": fields.zone}
        if fields.vehicle:
            zone_attrs["vehicle"] = fields.vehicle
        items.append(
            EvidenceItem(
                evidence_id=f"ev-pdf-estimate-zone{suffix}",
                source_type=SourceType.PDF,
                source_ref=f"{source_name}#Zone",
                claim=f"Le devis mentionne la zone de reparation : {fields.zone}.",
                confidence=0.95,
                attributes=zone_attrs,
            )
        )

    if fields.reference is not None:
        items.append(
            EvidenceItem(
                evidence_id=f"ev-pdf-estimate-ref{suffix}",
                source_type=SourceType.PDF,
                source_ref=f"{source_name}#Reference",
                claim=f"La reference du devis de reparation est {fields.reference}.",
                confidence=0.98,
                attributes={"reference": fields.reference},
            )
        )

    return items


class DocAgent:
    """Extrait les preuves structurées des devis/documents (`.txt` et `.pdf` via `pypdf`)."""

    name: str = "doc_agent"

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        """Analyse les pièces documentaires du dossier et renvoie des `EvidenceItem` tracés."""
        evidences: list[EvidenceItem] = []
        error_codes: list[PipelineErrorCode] = []
        warnings: list[str] = []

        doc_attachments = [att for att in claim.attachments if _is_document_attachment(att)]

        # Vérifie d'éventuelles anomalies documentaires déjà remontées à l'ingestion
        for issue in claim.issues:
            lower_path = issue.file_path.lower()
            if lower_path.endswith((".pdf", ".txt")) or "estimate" in lower_path or "devis" in lower_path:
                if issue.code == IngestionIssueCode.UNREADABLE_FILE:
                    code = PipelineErrorCode.LOW_QUALITY
                elif issue.code == IngestionIssueCode.MISSING_FILE:
                    code = PipelineErrorCode.EXTRACTION_FAILED
                else:
                    code = issue.code.to_pipeline_error()
                if code not in error_codes:
                    error_codes.append(code)
                warnings.append(issue.message)

        if doc_attachments:
            for idx, attachment in enumerate(doc_attachments):
                text, err_code, warn_msg = _read_attachment_text(attachment)
                if err_code is not None:
                    if err_code not in error_codes:
                        error_codes.append(err_code)
                    if warn_msg:
                        warnings.append(warn_msg)
                    continue

                assert text is not None
                clean_text, blocked = sanitize_document_text(text)
                if blocked:
                    warnings.append(
                        f"Tentative d'injection de prompt neutralisee dans {attachment.raw_path} "
                        f"({len(blocked)} ligne(s) ignoree(s))."
                    )
                fields = parse_repair_document(clean_text)
                if not fields.has_any_field:
                    if PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
                        error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
                    warnings.append(
                        f"Aucun champ exploitable (montant, date, zone, reference) extrait de {attachment.raw_path}."
                    )
                    continue

                source_name = Path(attachment.raw_path).name
                evidences.extend(_build_evidences(fields, source_name, idx))
        else:
            # Fallback sur les données structurées inline (utile pour synthetic-dataset/claims.json)
            inline = _extract_inline_synthetic_fields(claim.raw_data)
            if inline is not None:
                fields, source_prefix = inline
                evidences.extend(_build_evidences(fields, source_prefix, 0))
            else:
                if PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
                    error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
                warnings.append("Aucun document de reparation (.txt/.pdf) fourni pour ce dossier.")

        return ExtractionOutput(
            evidences=evidences,
            error_codes=error_codes,
            warnings=warnings,
        )