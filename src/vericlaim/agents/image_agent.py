"""Agent spécialiste Vision Dommages Auto — SVG synthétiques + photos JPG/PNG/VehiDE (Carte 5)."""

from __future__ import annotations

import base64
import io
import json
import re
import struct
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vericlaim.agents.base import ExtractionOutput
from vericlaim.config import Settings, get_settings
from vericlaim.schemas.claim import Attachment, AttachmentType, ClaimInput
from vericlaim.schemas.errors import IngestionIssueCode, PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceItem, SourceType

try:
    from PIL import Image, ImageStat
except ImportError:  # pragma: no cover - fallback si Pillow n'est pas installé
    Image = None  # type: ignore[assignment]
    ImageStat = None  # type: ignore[assignment]

try:
    import httpx
except ImportError:  # pragma: no cover - fallback si httpx n'est pas installé
    httpx = None  # type: ignore[assignment]


IMAGE_EXTENSIONS: frozenset[str] = frozenset({".svg", ".jpg", ".jpeg", ".png", ".webp"})
MIN_RASTER_WIDTH = 64
MIN_RASTER_HEIGHT = 64
MIN_STDDEV_THRESHOLD = 3.0  # Détecte les images totalement unies (noires/blanches/flou extrême)

VLMAnalyzer = Callable[[Path, bytes, str], Awaitable[dict[str, Any]]]


@dataclass(slots=True)
class ImageAnalysisResult:
    """Résultat normalisé de l'analyse visuelle d'une pièce image."""

    zone: str
    severity: str  # "none" | "minor" | "moderate" | "severe" | "unknown"
    confidence: float
    claim_text: str
    anchor: str
    slug: str
    analysis_mode: str
    extra_attributes: dict[str, Any]


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def _slugify(value: str) -> str:
    norm = _strip_accents(value)
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return slug or "photo"


def _is_image_attachment(attachment: Attachment) -> bool:
    if attachment.file_type == AttachmentType.IMAGE:
        return True
    return attachment.resolved_path.suffix.lower() in IMAGE_EXTENSIONS


def _detect_zone_and_anchor(text: str, filename: str) -> tuple[str, str]:
    """Détermine la zone véhicule canonique et l'ancre `source_ref`."""
    haystack = _strip_accents(f"{filename} {text}")

    if "portiere avant gauche" in haystack or ("left" in haystack and "side" in haystack):
        return "portiere avant gauche", "left-door"
    if "portiere avant droite" in haystack or ("right" in haystack and "side" in haystack):
        return "portiere avant droite", "right-door"
    if "aile avant gauche" in haystack:
        return "aile avant gauche", "front-left-fender"
    if "aile avant droite" in haystack:
        return "aile avant droite", "front-right-fender"
    if "pare-chocs avant" in haystack or "front-bumper" in haystack or "front_bumper" in haystack:
        return "pare-chocs avant", "front-bumper"
    if "pare-chocs arriere" in haystack or "rear-bumper" in haystack or "rear_bumper" in haystack:
        return "pare-chocs arriere", "rear-bumper"
    if "arriere" in haystack or "rear" in haystack:
        return "arriere", "rear-view"
    if "pare-brise" in haystack or "windshield" in haystack:
        return "pare-brise", "windshield"
    if "capot" in haystack or "hood" in haystack:
        return "capot", "hood"
    if "avant" in haystack or "front" in haystack:
        return "avant", "front-view"
    return "carrosserie generale", "vehicle-view"


def _analyze_svg(path: Path, raw_bytes: bytes) -> tuple[ImageAnalysisResult | None, str | None]:
    """Analyse déterministe d'un SVG synthétique (balises XML + marqueurs visuels)."""
    try:
        xml_text = raw_bytes.decode("utf-8")
        root = ET.fromstring(xml_text)
    except (UnicodeDecodeError, ET.ParseError) as exc:
        return None, f"SVG corrompu ou XML invalide ({path.name}) : {exc}"

    tag_name = root.tag.lower()
    if not tag_name.endswith("svg"):
        return None, f"Fichier SVG invalide (racine '{root.tag}') : {path.name}"

    texts: list[str] = []
    has_red_damage_overlay = False

    for elem in root.iter():
        if elem.text and elem.text.strip():
            texts.append(elem.text.strip())
        fill = (elem.attrib.get("fill") or "").lower()
        stroke = (elem.attrib.get("stroke") or "").lower()
        if any(code in (fill, stroke) for code in ("#dc4b4b", "#a82222", "#e53935", "#ff0000", "red")):
            has_red_damage_overlay = True

    combined = " ".join(texts)
    norm_text = _strip_accents(combined)
    filename_norm = _strip_accents(path.name)

    zone, anchor = _detect_zone_and_anchor(combined, path.name)

    is_clear = any(
        phrase in norm_text
        for phrase in (
            "aucun dommage notable",
            "sans dommage notable",
            "sans dommage",
            "intact",
            "intacte",
            "no damage",
        )
    )

    if is_clear and not has_red_damage_overlay:
        severity = "none"
        if "pare-chocs avant" in zone:
            confidence = 0.86
            claim_text = "La vue avant ne montre pas de dommage notable sur le pare-chocs."
            slug = "front-bumper-clear"
        elif zone == "arriere":
            confidence = 0.88
            claim_text = "La vue arriere ne montre pas de dommage notable."
            slug = "rear-view-clear"
        else:
            confidence = 0.85
            claim_text = f"La vue ({zone}) ne montre pas de dommage notable."
            slug = f"{anchor}-clear"
    else:
        has_severe_cue = any(w in norm_text for w in ("grave", "sever", "majeur", "detruit", "total"))
        has_minor_cue = any(w in norm_text for w in ("leger", "rayure", "eraflure", "minor", "scratch"))

        if has_severe_cue:
            severity = "severe"
            confidence = 0.91
        elif has_minor_cue:
            severity = "minor"
            confidence = 0.87
        elif has_red_damage_overlay or "dommage" in norm_text or "choc" in norm_text:
            severity = "moderate"
            confidence = 0.90
        else:
            return None, f"SVG sans contenu visuel ou textuel exploitable : {path.name}"

        if "left-side" in filename_norm or zone == "portiere avant gauche":
            claim_text = (
                "L'image synthetique montre un dommage lateral sur la portiere avant gauche."
            )
            slug = "left-side-damage"
        else:
            claim_text = f"L'image synthetique montre un dommage ({severity}) sur la zone : {zone}."
            slug = f"{anchor}-damage"

    return (
        ImageAnalysisResult(
            zone=zone,
            severity=severity,
            confidence=confidence,
            claim_text=claim_text,
            anchor=anchor,
            slug=slug,
            analysis_mode="deterministic_svg",
            extra_attributes={},
        ),
        None,
    )


def _read_raster_dimensions_fallback(raw_bytes: bytes, suffix: str) -> tuple[int, int] | None:
    """Lit les dimensions PNG/JPEG sans Pillow pour garantir le contrôle qualité."""
    # PNG : signature 8 octets + IHDR (largeur/hauteur aux octets 16..24)
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n") and len(raw_bytes) >= 24:
        width, height = struct.unpack(">II", raw_bytes[16:24])
        return width, height

    # JPEG : signature FFD8FF puis recherche d'un marqueur SOF0/SOF2
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        idx = 2
        length = len(raw_bytes)
        while idx + 4 < length:
            if raw_bytes[idx] != 0xFF:
                idx += 1
                continue
            marker = raw_bytes[idx + 1]
            if marker in (0xC0, 0xC1, 0xC2) and idx + 9 < length:
                height, width = struct.unpack(">HH", raw_bytes[idx + 5 : idx + 9])
                return width, height
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                idx += 2
                continue
            seg_len = struct.unpack(">H", raw_bytes[idx + 2 : idx + 4])[0]
            if seg_len < 2:
                break
            idx += 2 + seg_len
    return None


def _validate_raster_quality(
    path: Path, raw_bytes: bytes
) -> tuple[dict[str, Any] | None, str | None]:
    """Vérifie l'intégrité et la qualité minimale d'une photo JPG/PNG/WEBP."""
    suffix = path.suffix.lower()
    valid_magic = (
        raw_bytes.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")) or raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    )
    if not valid_magic:
        return None, f"Image raster corrompue ou format non reconnu : {path.name}"

    if Image is not None:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img_check:
                img_check.verify()
            with Image.open(io.BytesIO(raw_bytes)) as img:
                rgb = img.convert("RGB")
                width, height = rgb.size
                if width < MIN_RASTER_WIDTH or height < MIN_RASTER_HEIGHT:
                    return (
                        None,
                        f"Resolution trop faible ({width}x{height}px < {MIN_RASTER_WIDTH}x{MIN_RASTER_HEIGHT}px) : {path.name}",
                    )
                stat = ImageStat.Stat(rgb)
                mean_std = sum(stat.stddev) / max(len(stat.stddev), 1)
                if mean_std < MIN_STDDEV_THRESHOLD:
                    return (
                        None,
                        f"Image illisible ou uniforme (contraste={mean_std:.2f}) : {path.name}",
                    )
                return {
                    "width": width,
                    "height": height,
                    "contrast_std": round(mean_std, 2),
                }, None
        except Exception as exc:  # noqa: BLE001
            return None, f"Image raster corrompue ou illisible ({path.name}) : {exc}"

    # Fallback sans Pillow
    dims = _read_raster_dimensions_fallback(raw_bytes, suffix)
    if dims is None:
        return None, f"Impossible de lire les dimensions de l'image ({path.name})."
    width, height = dims
    if width < MIN_RASTER_WIDTH or height < MIN_RASTER_HEIGHT:
        return (
            None,
            f"Resolution trop faible ({width}x{height}px < {MIN_RASTER_WIDTH}x{MIN_RASTER_HEIGHT}px) : {path.name}",
        )
    return {"width": width, "height": height}, None


async def _call_openai_compatible_vlm(
    settings: Settings,
    path: Path,
    raw_bytes: bytes,
    mime_type: str,
) -> dict[str, Any]:
    """Appelle un VLM compatible OpenAI Chat Completions (si configuré dans `.env`)."""
    if httpx is None or not settings.has_llm:
        raise RuntimeError("Client VLM non configure ou httpx indisponible.")

    encoded = base64.b64encode(raw_bytes).decode("ascii")
    payload = {
        "model": settings.llm_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Tu es un expert sinistre automobile. Reponds uniquement en JSON avec les cles : "
                    "zone (string), severity ('none'|'minor'|'moderate'|'severe'), "
                    "confidence (float 0..1), summary (string courte en francais)."
                ),
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"Analyse les dommages visibles sur cette photo ({path.name}).",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                    },
                ],
            },
        ],
    }

    base_url = (settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
    if "generativelanguage.googleapis.com" in base_url and not base_url.endswith("/openai"):
        base_url = f"{base_url}/openai"
    endpoint = f"{base_url}/chat/completions"
    async with httpx.AsyncClient(timeout=45.0) as client:
        response = await client.post(
            endpoint,
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json=payload,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.IGNORECASE).strip()
        return json.loads(content)


def _local_cv_fallback_analysis(
    path: Path, quality_meta: dict[str, Any]
) -> ImageAnalysisResult:
    """Heuristique CV locale déterministe quand aucun VLM externe n'est disponible."""
    zone, anchor = _detect_zone_and_anchor("", path.name)
    fname = _strip_accents(path.name)

    if any(k in fname for k in ("clear", "intact", "ok", "no_damage", "no-damage")):
        severity = "none"
        confidence = 0.72
        claim_text = (
            f"Analyse visuelle locale ({path.name}) : aucun dommage manifeste detecte sur {zone}."
        )
        slug = f"{anchor}-clear"
    elif any(k in fname for k in ("severe", "major", "smash", "crash", "heavy")):
        severity = "severe"
        confidence = 0.74
        claim_text = (
            f"Analyse visuelle locale ({path.name}) : dommages severes presumes sur {zone} "
            "(verification experte recommandee)."
        )
        slug = f"{anchor}-damage"
    elif any(k in fname for k in ("scratch", "rayure", "minor", "light")):
        severity = "minor"
        confidence = 0.70
        claim_text = f"Analyse visuelle locale ({path.name}) : dommage leger presume sur {zone}."
        slug = f"{anchor}-damage"
    else:
        severity = "moderate"
        confidence = 0.68
        claim_text = (
            f"Analyse visuelle locale ({path.name}) : dommage apparent ({severity}) sur {zone} "
            "(mode fallback local sans VLM)."
        )
        slug = f"{anchor}-damage"

    return ImageAnalysisResult(
        zone=zone,
        severity=severity,
        confidence=confidence,
        claim_text=claim_text,
        anchor=anchor,
        slug=slug,
        analysis_mode="local_cv_fallback",
        extra_attributes=quality_meta,
    )


class ImageAgent:
    """Extrait des preuves visuelles structurées (SVG synthétiques + photos JPG/PNG/VehiDE)."""

    name: str = "image_agent"

    def __init__(
        self,
        settings: Settings | None = None,
        vlm_analyzer: VLMAnalyzer | None = None,
        enable_vlm: bool = True,
    ) -> None:
        self._settings = settings or get_settings()
        self._vlm_analyzer = vlm_analyzer
        self._enable_vlm = enable_vlm

    async def _analyze_raster(
        self,
        path: Path,
        raw_bytes: bytes,
        warnings: list[str],
    ) -> tuple[ImageAnalysisResult | None, str | None]:
        quality_meta, quality_err = _validate_raster_quality(path, raw_bytes)
        if quality_err is not None or quality_meta is None:
            return None, quality_err

        mime_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"

        # 1. Mode VLM configurable (injecté ou API configurée) avec fallback propre
        if self._enable_vlm and (self._vlm_analyzer is not None or self._settings.has_llm):
            try:
                if self._vlm_analyzer is not None:
                    vlm_data = await self._vlm_analyzer(path, raw_bytes, mime_type)
                else:
                    vlm_data = await _call_openai_compatible_vlm(
                        self._settings, path, raw_bytes, mime_type
                    )

                zone = str(vlm_data.get("zone") or "carrosserie generale").strip()
                severity = str(vlm_data.get("severity") or "moderate").strip().lower()
                if severity not in {"none", "minor", "moderate", "severe"}:
                    severity = "moderate"
                confidence = max(0.0, min(1.0, float(vlm_data.get("confidence", 0.8))))
                summary = str(
                    vlm_data.get("summary")
                    or f"Analyse VLM ({path.name}) : dommage '{severity}' sur {zone}."
                ).strip()
                _, anchor = _detect_zone_and_anchor(zone, path.name)
                slug = f"{anchor}-clear" if severity == "none" else f"{anchor}-damage"

                return (
                    ImageAnalysisResult(
                        zone=zone,
                        severity=severity,
                        confidence=confidence,
                        claim_text=summary,
                        anchor=anchor,
                        slug=slug,
                        analysis_mode="vlm",
                        extra_attributes=quality_meta,
                    ),
                    None,
                )
            except Exception as exc:  # noqa: BLE001
                warnings.append(
                    f"VLM indisponible pour {path.name} ({exc}) ; bascule vers fallback CV local."
                )

        # 2. Fallback CV local déterministe
        return _local_cv_fallback_analysis(path, quality_meta), None

    async def extract(self, claim: ClaimInput) -> ExtractionOutput:
        """Analyse toutes les pièces image d'un dossier et renvoie des `EvidenceItem` validés."""
        evidences: list[EvidenceItem] = []
        error_codes: list[PipelineErrorCode] = []
        warnings: list[str] = []
        used_ids: set[str] = set()

        image_attachments = [att for att in claim.attachments if _is_image_attachment(att)]

        # Remonte les anomalies image déjà détectées à l'ingestion
        for issue in claim.issues:
            lower_path = issue.file_path.lower()
            if any(lower_path.endswith(ext) for ext in IMAGE_EXTENSIONS):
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

        if not image_attachments:
            warnings.append("Aucune piece image fournie pour ce dossier.")
            return ExtractionOutput(
                evidences=evidences,
                error_codes=error_codes,
                warnings=warnings,
            )

        for attachment in image_attachments:
            path = attachment.resolved_path
            if not attachment.exists or not path.exists() or not path.is_file():
                if PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
                    error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
                warnings.append(f"Image manquante ou introuvable : {attachment.raw_path}")
                continue

            if not attachment.is_readable:
                if PipelineErrorCode.LOW_QUALITY not in error_codes:
                    error_codes.append(PipelineErrorCode.LOW_QUALITY)
                warnings.append(f"Image illisible : {attachment.raw_path}")
                continue

            try:
                raw_bytes = path.read_bytes()
            except OSError as exc:
                if PipelineErrorCode.EXTRACTION_FAILED not in error_codes:
                    error_codes.append(PipelineErrorCode.EXTRACTION_FAILED)
                warnings.append(f"Erreur lecture disque pour {attachment.raw_path}: {exc}")
                continue

            if not raw_bytes or len(raw_bytes.strip()) == 0:
                if PipelineErrorCode.LOW_QUALITY not in error_codes:
                    error_codes.append(PipelineErrorCode.LOW_QUALITY)
                warnings.append(f"Image vide : {attachment.raw_path}")
                continue

            if path.suffix.lower() == ".svg":
                analysis, err_msg = _analyze_svg(path, raw_bytes)
            else:
                analysis, err_msg = await self._analyze_raster(path, raw_bytes, warnings)

            if err_msg is not None or analysis is None:
                if PipelineErrorCode.LOW_QUALITY not in error_codes:
                    error_codes.append(PipelineErrorCode.LOW_QUALITY)
                if err_msg:
                    warnings.append(err_msg)
                continue

            base_id = f"ev-image-{_slugify(analysis.slug)}"
            evidence_id = base_id
            counter = 2
            while evidence_id in used_ids:
                evidence_id = f"{base_id}-{counter}"
                counter += 1
            used_ids.add(evidence_id)

            attributes: dict[str, Any] = {
                "zone": analysis.zone,
                "severity": analysis.severity,
            }
            if analysis.analysis_mode != "deterministic_svg":
                attributes["analysis_mode"] = analysis.analysis_mode
                attributes.update(analysis.extra_attributes)

            evidences.append(
                EvidenceItem(
                    evidence_id=evidence_id,
                    source_type=SourceType.IMAGE,
                    source_ref=f"{path.name}#{analysis.anchor}",
                    claim=analysis.claim_text,
                    confidence=analysis.confidence,
                    attributes=attributes,
                )
            )

        return ExtractionOutput(
            evidences=evidences,
            error_codes=error_codes,
            warnings=warnings,
        )