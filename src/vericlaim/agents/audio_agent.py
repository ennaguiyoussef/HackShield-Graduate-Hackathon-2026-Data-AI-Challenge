"""Agent spécialiste Audio / Transcript client (Carte 13 P2 Bonus)."""

from __future__ import annotations

import base64
import io
import json
import re
import unicodedata
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vericlaim.agents.base import ExtractionOutput
from vericlaim.agents.doc_agent import _normalize_amount, _normalize_date, sanitize_document_text
from vericlaim.agents.image_agent import _detect_zone_and_anchor
from vericlaim.config import Settings, get_settings
from vericlaim.schemas.claim import Attachment, AttachmentType, ClaimInput
from vericlaim.schemas.errors import IngestionIssueCode, PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceItem, SourceType

try:
    import httpx
except ImportError:  # pragma: no cover - fallback si httpx absent
    httpx = None  # type: ignore[assignment]


AUDIO_EXTENSIONS: frozenset[str] = frozenset({".wav", ".mp3", ".m4a", ".ogg"})
MIN_AUDIO_DURATION_SEC = 0.5
MIN_BINARY_AUDIO_BYTES = 128

AudioTranscriber = Callable[[Path, bytes, str], Awaitable[str]]

_AUDIO_MIME_TYPES: dict[str, str] = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}

_DATE_IN_SPEECH_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})\b")
_AMOUNT_IN_SPEECH_RE = re.compile(
    r"([0-9][0-9\s\u00a0.,]*)\s*(?:eur|euros?|€)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ParsedAudioFields:
    """Faits structurés extraits d'un enregistrement ou transcript client."""

    transcript: str
    incident_date: str | None = None
    zone: str | None = None
    amount_eur: int | float | None = None
    incident_type: str | None = None
    language: str = "fr"


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def _is_audio_attachment(attachment: Attachment) -> bool:
    if attachment.file_type == AttachmentType.AUDIO:
        return True
    return attachment.resolved_path.suffix.lower() in AUDIO_EXTENSIONS


def parse_audio_transcript(text: str) -> tuple[ParsedAudioFields, list[str]]:
    """Assainit un transcript audio contre les injections puis extrait les faits clés."""
    clean_text, blocked = sanitize_document_text(text)
    clean_text = " ".join(clean_text.splitlines()).strip()
    ascii_norm = _strip_accents(clean_text)

    incident_date: str | None = None
    date_match = _DATE_IN_SPEECH_RE.search(ascii_norm)
    if date_match:
        incident_date = _normalize_date(date_match.group(1))

    amount_eur: int | float | None = None
    amount_match = _AMOUNT_IN_SPEECH_RE.search(ascii_norm)
    if amount_match:
        amount_eur = _normalize_amount(amount_match.group(1))

    detected_zone, _ = _detect_zone_and_anchor(clean_text, "")
    zone: str | None = None if detected_zone == "carrosserie generale" else detected_zone

    incident_type: str | None = None
    if any(k in ascii_norm for k in ("panne moteur", "panne mecanique", "engine failure", "mechanical")):
        incident_type = "mechanical_failure"
    elif any(k in ascii_norm for k in ("collision", "choc", "accrochage", "impact", "parking", "stationnement")):
        incident_type = "collision"

    return (
        ParsedAudioFields(
            transcript=clean_text,
            incident_date=incident_date,
            zone=zone,
            amount_eur=amount_eur,
            incident_type=incident_type,
        ),
        blocked,
    )


def _validate_audio_file(
    path: Path, raw_bytes: bytes
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Vérifie la lisibilité et la durée/signature d'une pièce audio ou d'un transcript JSON."""
    suffix = path.suffix.lower()

    if suffix == ".json":
        try:
            payload = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, None, f"Transcript JSON invalide ({path.name}) : {exc}"
        if not isinstance(payload, dict):
            return None, None, f"Transcript JSON malforme ({path.name}) : objet attendu."
        transcript = payload.get("transcript") or payload.get("text")
        if not isinstance(transcript, str) or not transcript.strip():
            return None, None, f"Transcript JSON vide ou sans champ 'transcript' ({path.name})."
        meta: dict[str, Any] = {"analysis_mode": "transcript_json"}
        if payload.get("duration_sec") is not None:
            meta["duration_sec"] = float(payload["duration_sec"])
        return meta, transcript.strip(), None

    if suffix == ".wav":
        try:
            with wave.open(io.BytesIO(raw_bytes), "rb") as wav_file:
                nframes = wav_file.getnframes()
                framerate = wav_file.getframerate()
                channels = wav_file.getnchannels()
        except Exception as exc:  # noqa: BLE001
            return None, None, f"Fichier WAV corrompu ou illisible ({path.name}) : {exc}"

        if nframes <= 0 or framerate <= 0:
            return None, None, f"Fichier WAV vide ou frequence invalide ({path.name})."
        duration_sec = nframes / float(framerate)
        if duration_sec < MIN_AUDIO_DURATION_SEC:
            return (
                None,
                None,
                f"Enregistrement audio trop court ({duration_sec:.2f}s < {MIN_AUDIO_DURATION_SEC}s) : {path.name}",
            )
        return (
            {
                "duration_sec": round(duration_sec, 2),
                "sample_rate": framerate,
                "channels": channels,
            },
            None,
            None,
        )

    if len(raw_bytes) < MIN_BINARY_AUDIO_BYTES:
        return None, None, f"Fichier audio trop petit ou tronque ({len(raw_bytes)} octets) : {path.name}"

    if suffix == ".mp3":
        valid_mp3 = raw_bytes.startswith(b"ID3") or (
            len(raw_bytes) >= 2 and raw_bytes[0] == 0xFF and raw_bytes[1] in (0xFB, 0xF3, 0xF2)
        )
        if not valid_mp3:
            return None, None, f"En-tete MP3 invalide ou corrompu ({path.name})."
    elif suffix == ".m4a":
        if len(raw_bytes) < 8 or raw_bytes[4:8] != b"ftyp":
            return None, None, f"En-tete M4A invalide ou corrompu ({path.name})."
    elif suffix == ".ogg":
        if not raw_bytes.startswith(b"OggS"):
            return None, None, f"En-tete OGG invalide ou corrompu ({path.name})."
    else:
        return None, None, f"Format audio non reconnu ({path.name})."

    return {"size_bytes": len(raw_bytes)}, None, None


async def _transcribe_with_gemini(
    settings: Settings,
    path: Path,
    raw_bytes: bytes,
    mime_type: str,
) -> str:
    """Transcrit une pièce audio via l'API native Gemini (si activée et configurée)."""
    if httpx is None or not settings.has_llm:
        raise RuntimeError("Transcription Gemini indisponible (httpx ou cle LLM manquante).")

    base = (settings.llm_base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    base = base.removesuffix("/openai")

    endpoint = f"{base}/models/{settings.llm_model}:generateContent"
    encoded = base64.b64encode(raw_bytes).decode("ascii")
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Transcris fidelement cet enregistrement audio de declaration de sinistre "
                            "automobile en francais, sans ajouter d'interpretation."
                        )
                    },
                    {"inline_data": {"mime_type": mime_type, "data": encoded}},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.0},
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            endpoint,
            params={"key": settings.llm_api_key},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        parts = data["candidates"][0]["content"]["parts"]
        return " ".join(str(part.get("text", "")).strip() for part in parts if part.get("text")).strip()


def _load_sibling_transcript(path: Path) -> str | None:
    txt_sibling = path.with_suffix(".transcript.txt")
    if txt_sibling.is_file():
        content = txt_sibling.read_text(encoding="utf-8", errors="ignore").strip()
        if content:
            return content

    json_sibling = path.with_suffix(".transcript.json")
    if json_sibling.is_file():
        try:
            payload = json.loads(json_sibling.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                val = payload.get("transcript") or payload.get("text")
                if isinstance(val, str) and val.strip():
                    return val.strip()
        except (OSError, json.JSONDecodeError):
            return None
    return None


def _extract_inline_audio_transcript(raw_data: dict[str, Any]) -> str | None:
    raw = raw_data.get("audio_transcript")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    if isinstance(raw, dict):
        val = raw.get("transcript") or raw.get("text")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _build_audio_evidences(
    fields: ParsedAudioFields,
    source_name: str,
    quality_meta: dict[str, Any],
    index: int,
    analysis_mode: str,
) -> list[EvidenceItem]:
    suffix = "" if index == 0 else f"-{index + 1}"
    items: list[EvidenceItem] = []

    if fields.transcript:
        attrs: dict[str, Any] = {
            "transcript": fields.transcript,
            "language": fields.language,
            "analysis_mode": analysis_mode,
            **quality_meta,
        }
        if fields.incident_type:
            attrs["incident_type"] = fields.incident_type
        items.append(
            EvidenceItem(
                evidence_id=f"ev-audio-transcript{suffix}",
                source_type=SourceType.AUDIO,
                source_ref=f"{source_name}#transcript",
                claim=f"Declaration vocale du sinistre ({source_name}) : {fields.transcript}",
                confidence=0.90 if analysis_mode != "local_audio_metadata" else 0.65,
                attributes=attrs,
            )
        )

    if fields.incident_date is not None:
        # Vérification stricte date ISO valide
        try:
            datetime.strptime(fields.incident_date, "%Y-%m-%d")
        except ValueError:
            pass
        else:
            items.append(
                EvidenceItem(
                    evidence_id=f"ev-audio-incident-date{suffix}",
                    source_type=SourceType.AUDIO,
                    source_ref=f"{source_name}#date",
                    claim=f"Le temoignage audio situe l'incident au {fields.incident_date}.",
                    confidence=0.88,
                    attributes={"incident_date": fields.incident_date},
                )
            )

    if fields.zone is not None:
        items.append(
            EvidenceItem(
                evidence_id=f"ev-audio-damage-zone{suffix}",
                source_type=SourceType.AUDIO,
                source_ref=f"{source_name}#zone",
                claim=f"Le temoignage audio mentionne des dommages sur : {fields.zone}.",
                confidence=0.87,
                attributes={"zone": fields.zone},
            )
        )

    if fields.amount_eur is not None:
        items.append(
            EvidenceItem(
                evidence_id=f"ev-audio-claimed-amount{suffix}",
                source_type=SourceType.AUDIO,
                source_ref=f"{source_name}#amount",
                claim=f"Le temoignage audio evoque un montant de {fields.amount_eur} EUR.",
                confidence=0.84,
                attributes={"amount_eur": fields.amount_eur},
            )
        )

    return items


class AudioAgent:
    """Extrait des preuves typées `audio` depuis enregistrements audio ou transcripts."""

    name: str = "audio_agent"

    def __init__(
        self,
        settings: Settings | None = None,
        transcriber: AudioTranscriber | None = None,
        enable_llm_transcription: bool = False,
    ) -> None:
        self._settings = settings or get_settings()
        self._transcriber = transcriber
        self._enable_llm_transcription = enable_llm_transcription

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        """Analyse les pièces audio optionnelles du dossier sans bloquer les dossiers sans audio."""
        evidences: list[EvidenceItem] = []
        error_codes: list[PipelineErrorCode] = []
        warnings: list[str] = []

        audio_attachments = [att for att in claim.attachments if _is_audio_attachment(att)]

        for issue in claim.issues:
            lower_path = issue.file_path.lower()
            if any(lower_path.endswith(ext) for ext in AUDIO_EXTENSIONS) or "audio" in lower_path:
                code = (
                    PipelineErrorCode.LOW_QUALITY
                    if issue.code == IngestionIssueCode.UNREADABLE_FILE
                    else PipelineErrorCode.EXTRACTION_FAILED
                    if issue.code == IngestionIssueCode.MISSING_FILE
                    else issue.code.to_pipeline_error()
                )
                if code not in error_codes:
                    error_codes.append(code)
                warnings.append(issue.message)

        if not audio_attachments:
            inline_transcript = _extract_inline_audio_transcript(claim.raw_data)
            if inline_transcript is not None:
                fields, blocked = parse_audio_transcript(inline_transcript)
                if blocked:
                    warnings.append(
                        f"Tentative d'injection de prompt neutralisee dans audio_transcript ({len(blocked)} ligne(s) ignoree(s))."
                    )
                if fields.transcript:
                    evidences.extend(
                        _build_audio_evidences(
                            fields,
                            "claim.json#audio_transcript",
                            {},
                            0,
                            "inline_transcript",
                        )
                    )
            return ExtractionOutput(evidences=evidences, error_codes=error_codes, warnings=warnings)

        for idx, attachment in enumerate(audio_attachments):
            path = attachment.resolved_path
            if not attachment.exists or not path.exists() or not path.is_file():
                if PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
                    error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
                warnings.append(f"Piece audio manquante ou introuvable : {attachment.raw_path}")
                continue

            if not attachment.is_readable:
                if PipelineErrorCode.LOW_QUALITY not in error_codes:
                    error_codes.append(PipelineErrorCode.LOW_QUALITY)
                warnings.append(f"Piece audio illisible : {attachment.raw_path}")
                continue

            try:
                raw_bytes = path.read_bytes()
            except OSError as exc:
                if PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
                    error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
                warnings.append(f"Erreur lecture audio {attachment.raw_path} : {exc}")
                continue

            if not raw_bytes:
                if PipelineErrorCode.LOW_QUALITY not in error_codes:
                    error_codes.append(PipelineErrorCode.LOW_QUALITY)
                warnings.append(f"Piece audio vide : {attachment.raw_path}")
                continue

            quality_meta, inline_json_transcript, err_msg = _validate_audio_file(path, raw_bytes)
            if err_msg is not None or quality_meta is None:
                if PipelineErrorCode.LOW_QUALITY not in error_codes:
                    error_codes.append(PipelineErrorCode.LOW_QUALITY)
                if err_msg:
                    warnings.append(err_msg)
                continue

            transcript_text: str | None = inline_json_transcript
            analysis_mode = str(quality_meta.pop("analysis_mode", "transcript"))

            if transcript_text is None and self._transcriber is not None:
                mime = _AUDIO_MIME_TYPES.get(path.suffix.lower(), "audio/wav")
                try:
                    transcript_text = (await self._transcriber(path, raw_bytes, mime)).strip()
                    analysis_mode = "custom_transcriber"
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Erreur transcripteur audio pour {path.name} : {exc}")

            if (
                transcript_text is None
                and self._enable_llm_transcription
                and self._settings.has_llm
            ):
                mime = _AUDIO_MIME_TYPES.get(path.suffix.lower(), "audio/wav")
                try:
                    transcript_text = await _transcribe_with_gemini(
                        self._settings, path, raw_bytes, mime
                    )
                    analysis_mode = "gemini_audio"
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Transcription Gemini indisponible pour {path.name} : {exc}")

            if transcript_text is None:
                transcript_text = _load_sibling_transcript(path)
                if transcript_text is not None:
                    analysis_mode = "sibling_transcript"

            if transcript_text is None:
                transcript_text = _extract_inline_audio_transcript(claim.raw_data)
                if transcript_text is not None:
                    analysis_mode = "inline_transcript"

            if transcript_text:
                fields, blocked = parse_audio_transcript(transcript_text)
                if blocked:
                    warnings.append(
                        f"Tentative d'injection de prompt neutralisee dans {attachment.raw_path} "
                        f"({len(blocked)} ligne(s) ignoree(s))."
                    )
                if not fields.transcript:
                    if PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
                        error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
                    warnings.append(f"Transcript audio inutilisable apres assainissement : {path.name}")
                    continue
                evidences.extend(
                    _build_audio_evidences(fields, path.name, quality_meta, idx, analysis_mode)
                )
            else:
                suffix = "" if idx == 0 else f"-{idx + 1}"
                duration_label = quality_meta.get("duration_sec", "inconnue")
                evidences.append(
                    EvidenceItem(
                        evidence_id=f"ev-audio-recording{suffix}",
                        source_type=SourceType.AUDIO,
                        source_ref=f"{path.name}#metadata",
                        claim=(
                            f"Enregistrement audio valide ({path.name}, duree {duration_label}s) "
                            "en attente de transcription detaillee."
                        ),
                        confidence=0.65,
                        attributes={"analysis_mode": "local_audio_metadata", **quality_meta},
                    )
                )

        return ExtractionOutput(evidences=evidences, error_codes=error_codes, warnings=warnings)
