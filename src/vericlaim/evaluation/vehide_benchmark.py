"""Benchmark Vision sur échantillon VehiDE (local partiel, Google Drive/Colab ou Kaggle — Carte 13 P2)."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import time
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vericlaim.agents.image_agent import ImageAgent, VLMAnalyzer
from vericlaim.config import Settings, get_settings
from vericlaim.ingestion.classifier import classify_attachment
from vericlaim.ingestion.validator import validate_attachment_file
from vericlaim.schemas.claim import Attachment, ClaimInput
from vericlaim.schemas.errors import PipelineErrorCode

_IMAGE_EXTS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp"})
_NO_DAMAGE_LABELS: frozenset[str] = frozenset(
    {"none", "no_damage", "no-damage", "clear", "intact", "xe_binh_thuong", "normal"}
)
_MINOR_LABELS: frozenset[str] = frozenset(
    {"tray_son", "scratch", "minor", "paint_scratch", "eraflure", "rayure"}
)
_SEVERE_LABELS: frozenset[str] = frozenset(
    {"vo_kinh", "mat_bo_phan", "thung", "rach", "severe", "shatter", "broken_glass", "missing_part", "torn"}
)


class VehideSampleEntry(BaseModel):
    """Entrée annotée VehiDE appariée à une image existante sur disque."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    image_path: str
    classes: list[str] = Field(default_factory=list)
    ground_truth_has_damage: bool
    ground_truth_severity: str


class VehideSampleEvaluation(BaseModel):
    """Résultat d'évaluation d'une photo VehiDE par `ImageAgent`."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    ground_truth_has_damage: bool
    ground_truth_severity: str
    predicted_has_damage: bool
    predicted_severity: str
    predicted_zone: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    analysis_mode: str
    latency_ms: float = Field(ge=0.0)
    error_codes: list[str] = Field(default_factory=list)


class VehideBenchmarkReport(BaseModel):
    """Rapport agrégé du benchmark Vision VehiDE (sans aucune image binaire)."""

    model_config = ConfigDict(extra="forbid")

    dataset_source: str
    dataset_dir_present: bool
    annotation_file: str | None = None
    analysis_mode: str
    total_annotations_found: int = Field(ge=0)
    matched_local_images: int = Field(ge=0)
    evaluated_samples: int = Field(ge=0)
    damage_detection_accuracy: float = Field(ge=0.0, le=1.0)
    damage_precision: float = Field(ge=0.0, le=1.0)
    damage_recall: float = Field(ge=0.0, le=1.0)
    damage_f1: float = Field(ge=0.0, le=1.0)
    confusion_matrix: dict[str, int]
    severity_exact_match_rate: float = Field(ge=0.0, le=1.0)
    low_quality_count: int = Field(ge=0)
    low_quality_rate: float = Field(ge=0.0, le=1.0)
    avg_latency_ms: float = Field(ge=0.0)
    p95_latency_ms: float = Field(ge=0.0)
    class_distribution: dict[str, int] = Field(default_factory=dict)
    sample_results: list[VehideSampleEvaluation] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _discover_annotation_file(dataset_dir: Path) -> Path | None:
    preferred = ("0Val_via_annos.json", "0Train_via_annos.json")
    for name in preferred:
        candidate = dataset_dir / name
        if candidate.is_file():
            return candidate
    for pattern in ("*annos*.json", "*.json"):
        matches = sorted(p for p in dataset_dir.glob(pattern) if p.is_file())
        if matches:
            return matches[0]
    return None


def _index_local_images(dataset_dir: Path) -> dict[str, Path]:
    """Indexe récursivement les images disponibles (gère `validation/validation/`, `image/image/`, etc.)."""
    index: dict[str, Path] = {}
    for path in dataset_dir.rglob("*"):
        if path.is_file() and path.suffix.lower() in _IMAGE_EXTS:
            index.setdefault(path.name.lower(), path.resolve())
    return index


def _resolve_image_path(
    dataset_dir: Path, filename: str, image_index: dict[str, Path]
) -> Path | None:
    direct = (dataset_dir / filename).resolve()
    if direct.is_file():
        return direct
    clean_name = Path(filename).name.lower()
    return image_index.get(clean_name)


def _extract_region_classes(regions: Any) -> list[str]:
    classes: list[str] = []
    if isinstance(regions, dict):
        items = list(regions.values())
    elif isinstance(regions, list):
        items = regions
    else:
        items = []

    for region in items:
        if not isinstance(region, dict):
            continue
        raw_class = (
            region.get("class")
            or region.get("label")
            or region.get("category")
            or (region.get("region_attributes") or {}).get("class")
            or (region.get("region_attributes") or {}).get("label")
            or (region.get("region_attributes") or {}).get("damage")
        )
        if raw_class is not None:
            norm = str(raw_class).strip().lower()
            if norm:
                classes.append(norm)
    return classes


def _map_classes_to_truth(classes: list[str]) -> tuple[bool, str]:
    non_empty = [c for c in classes if c not in _NO_DAMAGE_LABELS]
    if not non_empty:
        return False, "none"
    if any(c in _SEVERE_LABELS for c in non_empty):
        return True, "severe"
    if all(c in _MINOR_LABELS for c in non_empty):
        return True, "minor"
    return True, "moderate"


def load_vehide_samples(
    dataset_dir: Path,
    annotation_file: Path | None = None,
) -> tuple[list[VehideSampleEntry], int, Path | None]:
    """Charge les annotations VIA VehiDE et ne retient que les images présentes sur disque."""
    if not dataset_dir.exists() or not dataset_dir.is_dir():
        return [], 0, None

    anno_path = annotation_file if annotation_file is not None else _discover_annotation_file(dataset_dir)
    if anno_path is None or not anno_path.is_file():
        return [], 0, None

    raw_data = json.loads(anno_path.read_text(encoding="utf-8"))
    records: list[dict[str, Any]] = []
    if isinstance(raw_data, dict):
        for key, value in raw_data.items():
            if isinstance(value, dict):
                entry = dict(value)
                entry.setdefault("filename", entry.get("name") or key)
                records.append(entry)
    elif isinstance(raw_data, list):
        records = [item for item in raw_data if isinstance(item, dict)]

    image_index = _index_local_images(dataset_dir)
    samples: list[VehideSampleEntry] = []
    for rec in records:
        filename = str(rec.get("name") or rec.get("filename") or "").strip()
        if not filename:
            continue
        classes = _extract_region_classes(rec.get("regions"))
        has_damage, severity = _map_classes_to_truth(classes)
        resolved = _resolve_image_path(dataset_dir, filename, image_index)
        if resolved is None:
            continue
        samples.append(
            VehideSampleEntry(
                filename=Path(filename).name,
                image_path=str(resolved),
                classes=classes,
                ground_truth_has_damage=has_damage,
                ground_truth_severity=severity,
            )
        )

    return samples, len(records), anno_path


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def _safe_div(num: float, den: float) -> float:
    return round(num / den, 4) if den > 0 else 0.0


async def run_vehide_benchmark(
    dataset_dir: str | Path | None = None,
    *,
    annotation_file: str | Path | None = None,
    max_samples: int = 30,
    seed: int = 42,
    enable_vlm: bool = False,
    vlm_analyzer: VLMAnalyzer | None = None,
    rate_limit_delay_sec: float = 0.0,
    output_path: str | Path | None = None,
    settings: Settings | None = None,
) -> VehideBenchmarkReport:
    """Exécute `ImageAgent` sur un échantillon local/Drive/Kaggle VehiDE et calcule les métriques."""
    cfg = settings or get_settings()
    target_dir = Path(dataset_dir) if dataset_dir is not None else (cfg.project_root / "data" / "vehide")
    anno_path_arg = Path(annotation_file) if annotation_file is not None else None

    samples, total_annos, resolved_anno = load_vehide_samples(target_dir, anno_path_arg)
    requested_mode = "vlm" if (enable_vlm and (vlm_analyzer is not None or cfg.has_llm)) else "local_cv_fallback"

    if not target_dir.exists() or resolved_anno is None or not samples:
        reason = (
            f"Repertoire VehiDE absent ({target_dir})."
            if not target_dir.exists()
            else f"Aucune image appariee avec les annotations dans {target_dir}."
        )
        report = VehideBenchmarkReport(
            dataset_source=str(target_dir),
            dataset_dir_present=target_dir.exists() and bool(samples),
            annotation_file=str(resolved_anno) if resolved_anno else None,
            analysis_mode=requested_mode,
            total_annotations_found=total_annos,
            matched_local_images=len(samples),
            evaluated_samples=0,
            damage_detection_accuracy=0.0,
            damage_precision=0.0,
            damage_recall=0.0,
            damage_f1=0.0,
            confusion_matrix={"tp": 0, "fp": 0, "tn": 0, "fn": 0},
            severity_exact_match_rate=0.0,
            low_quality_count=0,
            low_quality_rate=0.0,
            avg_latency_ms=0.0,
            p95_latency_ms=0.0,
            class_distribution={},
            sample_results=[],
            notes=[
                reason,
                "Deposez un echantillon VehiDE (0Val_via_annos.json + images/) ou montez Google Drive / Kaggle puis relancez.",
            ],
        )
        if output_path is not None:
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return report

    selected = list(samples)
    if max_samples > 0 and len(selected) > max_samples:
        rng = random.Random(seed)
        selected = rng.sample(selected, max_samples)

    agent = ImageAgent(settings=cfg, vlm_analyzer=vlm_analyzer, enable_vlm=enable_vlm)
    evaluations: list[VehideSampleEvaluation] = []
    class_counter: Counter[str] = Counter()
    latencies: list[float] = []

    tp = fp = tn = fn = 0
    severity_matches = 0
    low_quality_count = 0

    for idx, sample in enumerate(selected):
        for cls_name in sample.classes or ["none"]:
            class_counter[cls_name] += 1

        img_path = Path(sample.image_path)
        att = Attachment(
            raw_path=sample.filename,
            resolved_path=img_path,
            file_type=classify_attachment(img_path, "image"),
        )
        issue = validate_attachment_file(att)
        claim = ClaimInput(
            claim_id=f"CLM-VEHIDE-{idx + 1:04d}",
            policy_id="POL-VEHIDE-BENCH",
            domain="auto",
            incident_date="2026-11-20",
            incident_type="collision",
            incident_description="Benchmark vision vehicule VehiDE.",
            estimated_amount_eur=1000.0,
            attachments=[att],
            issues=[issue] if issue else [],
        )

        t0 = time.perf_counter()
        out = await agent.extract(claim)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        latencies.append(latency_ms)

        error_strs = [code.value for code in out.error_codes]
        if PipelineErrorCode.LOW_QUALITY in out.error_codes:
            low_quality_count += 1

        if out.evidences:
            ev = out.evidences[0]
            attrs = ev.attributes or {}
            pred_severity = str(attrs.get("severity") or "unknown").lower()
            pred_zone = str(attrs.get("zone")) if attrs.get("zone") else None
            pred_has_damage = pred_severity not in {"none", "unknown"}
            confidence = float(ev.confidence)
            sample_mode = str(attrs.get("analysis_mode") or requested_mode)
        else:
            pred_severity = "unknown"
            pred_zone = None
            pred_has_damage = False
            confidence = 0.0
            sample_mode = requested_mode

        if sample.ground_truth_has_damage and pred_has_damage:
            tp += 1
        elif not sample.ground_truth_has_damage and pred_has_damage:
            fp += 1
        elif not sample.ground_truth_has_damage and not pred_has_damage:
            tn += 1
        else:
            fn += 1

        if pred_severity == sample.ground_truth_severity:
            severity_matches += 1

        evaluations.append(
            VehideSampleEvaluation(
                filename=sample.filename,
                ground_truth_has_damage=sample.ground_truth_has_damage,
                ground_truth_severity=sample.ground_truth_severity,
                predicted_has_damage=pred_has_damage,
                predicted_severity=pred_severity,
                predicted_zone=pred_zone,
                confidence=confidence,
                analysis_mode=sample_mode,
                latency_ms=latency_ms,
                error_codes=error_strs,
            )
        )

        if rate_limit_delay_sec > 0 and idx + 1 < len(selected):
            await asyncio.sleep(rate_limit_delay_sec)

    total = len(evaluations)
    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)

    mode_counts = Counter(item.analysis_mode for item in evaluations)
    dominant_mode = mode_counts.most_common(1)[0][0] if mode_counts else requested_mode
    notes = [
        "Benchmark execute hors Git sur dataset VehiDE (Apache 2.0) — aucune image binaire exportee."
    ]
    if requested_mode == "vlm" and mode_counts.get("local_cv_fallback", 0) > 0:
        notes.append(
            f"Bascule locale sur {mode_counts['local_cv_fallback']}/{total} image(s) "
            "(quota ou erreur VLM temporaire)."
        )

    report = VehideBenchmarkReport(
        dataset_source=str(target_dir),
        dataset_dir_present=True,
        annotation_file=str(resolved_anno),
        analysis_mode=dominant_mode,
        total_annotations_found=total_annos,
        matched_local_images=len(samples),
        evaluated_samples=total,
        damage_detection_accuracy=_safe_div(tp + tn, total),
        damage_precision=precision,
        damage_recall=recall,
        damage_f1=f1,
        confusion_matrix={"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        severity_exact_match_rate=_safe_div(severity_matches, total),
        low_quality_count=low_quality_count,
        low_quality_rate=_safe_div(low_quality_count, total),
        avg_latency_ms=round(sum(latencies) / total, 3) if total else 0.0,
        p95_latency_ms=_percentile(latencies, 95.0),
        class_distribution=dict(sorted(class_counter.items())),
        sample_results=evaluations,
        notes=notes,
    )

    if output_path is not None:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    return report


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark Vision VeriClaim sur un echantillon VehiDE (local, Drive ou Kaggle)."
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=None,
        help="Dossier contenant les annotations VIA et le sous-dossier image/ (defaut: data/vehide).",
    )
    parser.add_argument(
        "--annotation-file",
        type=Path,
        default=None,
        help="Chemin explicite vers 0Val_via_annos.json ou 0Train_via_annos.json.",
    )
    parser.add_argument("--max-samples", type=int, default=30, help="Nombre maximal d'images.")
    parser.add_argument("--seed", type=int, default=42, help="Graine d'echantillonnage.")
    parser.add_argument("--vlm", action="store_true", help="Active l'appel VLM configure dans .env.")
    parser.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="Pause (en secondes) entre deux appels VLM pour menager le quota gratuit.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Chemin JSON de sortie optionnel (ex: results/vehide-benchmark.json).",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    report = asyncio.run(
        run_vehide_benchmark(
            dataset_dir=args.dataset_dir,
            annotation_file=args.annotation_file,
            max_samples=args.max_samples,
            seed=args.seed,
            enable_vlm=args.vlm,
            rate_limit_delay_sec=args.delay,
            output_path=args.output,
        )
    )
    print(
        json.dumps(
            {
                "dataset_dir_present": report.dataset_dir_present,
                "analysis_mode": report.analysis_mode,
                "matched_local_images": report.matched_local_images,
                "evaluated_samples": report.evaluated_samples,
                "damage_detection_accuracy": report.damage_detection_accuracy,
                "damage_f1": report.damage_f1,
                "low_quality_count": report.low_quality_count,
                "avg_latency_ms": report.avg_latency_ms,
                "p95_latency_ms": report.p95_latency_ms,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
