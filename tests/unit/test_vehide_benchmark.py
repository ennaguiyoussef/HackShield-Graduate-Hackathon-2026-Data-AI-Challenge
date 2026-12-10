"""Tests unitaires du benchmark Vision VehiDE sans images lourdes dans Git (Carte 13 P2)."""

from __future__ import annotations

import asyncio
import json
import struct
import zlib
from pathlib import Path

from vericlaim.evaluation.vehide_benchmark import run_vehide_benchmark


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _write_test_png(path: Path, width: int = 128, height: int = 128) -> None:
    """Génère un PNG RGB valide non uniforme sans dépendance externe."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows.extend(((x * 3) % 256, (y * 5) % 256, ((x + y) * 2) % 256))
    idat = zlib.compress(bytes(rows))
    payload = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    path.write_bytes(payload)


def test_vehide_benchmark_missing_dataset_handles_gracefully(tmp_path: Path) -> None:
    missing_dir = tmp_path / "absent_vehide"
    report = asyncio.run(run_vehide_benchmark(dataset_dir=missing_dir, max_samples=10))
    assert report.dataset_dir_present is False
    assert report.evaluated_samples == 0
    assert report.matched_local_images == 0
    assert report.damage_f1 == 0.0
    assert len(report.notes) >= 1


def test_vehide_benchmark_via_annotations_partial_images_and_vlm_mock(tmp_path: Path) -> None:
    vehide_dir = tmp_path / "vehide_sample"
    img_dir = vehide_dir / "image"
    img_dir.mkdir(parents=True)

    _write_test_png(img_dir / "car_dent_01.png")
    _write_test_png(img_dir / "car_scratch_02.png")
    _write_test_png(img_dir / "car_clear_03.png")
    # Image corrompue pour vérifier le comptage low_quality
    (img_dir / "car_corrupted_04.png").write_bytes(b"not_a_real_png_image_payload")

    # Format VIA officiel VehiDE + 1 entrée manquante (filtrée proprement en mode partiel)
    annos = [
        {"name": "car_dent_01.png", "regions": [{"class": "mop_lom"}]},
        {"name": "car_scratch_02.png", "regions": [{"class": "tray_son"}]},
        {"name": "car_clear_03.png", "regions": [{"class": "xe_binh_thuong"}]},
        {"name": "car_corrupted_04.png", "regions": [{"class": "vo_kinh"}]},
        {"name": "not_downloaded_05.png", "regions": [{"class": "mop_lom"}]},
    ]
    (vehide_dir / "0Val_via_annos.json").write_text(json.dumps(annos), encoding="utf-8")

    out_json = tmp_path / "vehide-benchmark.json"

    async def mock_vlm(path: Path, raw_bytes: bytes, mime: str) -> dict[str, object]:
        assert len(raw_bytes) > 0
        if "clear" in path.name:
            return {"zone": "avant", "severity": "none", "confidence": 0.94, "summary": "RAS"}
        if "scratch" in path.name:
            return {
                "zone": "portiere avant gauche",
                "severity": "minor",
                "confidence": 0.89,
                "summary": "Rayure legere",
            }
        return {
            "zone": "pare-chocs avant",
            "severity": "moderate",
            "confidence": 0.92,
            "summary": "Enfoncement modere",
        }

    report = asyncio.run(
        run_vehide_benchmark(
            dataset_dir=vehide_dir,
            max_samples=10,
            enable_vlm=True,
            vlm_analyzer=mock_vlm,
            output_path=out_json,
        )
    )

    assert report.dataset_dir_present is True
    assert report.total_annotations_found == 5
    assert report.matched_local_images == 4
    assert report.evaluated_samples == 4
    assert report.low_quality_count == 1
    assert report.confusion_matrix == {"tp": 2, "fp": 0, "tn": 1, "fn": 1}
    assert report.damage_precision == 1.0
    assert report.damage_recall == 0.6667
    assert report.p95_latency_ms >= 0.0
    assert out_json.is_file()

    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["evaluated_samples"] == 4
    assert "iVBOR" not in out_json.read_text(encoding="utf-8")

    # Vérifie aussi le mode fallback local déterministe (sans VLM)
    local_report = asyncio.run(run_vehide_benchmark(dataset_dir=vehide_dir, enable_vlm=False))
    assert local_report.evaluated_samples == 4
    assert local_report.analysis_mode == "local_cv_fallback"


def test_vehide_benchmark_resolves_nested_kaggle_directories(tmp_path: Path) -> None:
    """Reproduit l'arborescence imbriquée réelle Kaggle (`validation/validation/`)."""
    vehide_dir = tmp_path / "vehide_nested"
    nested_dir = vehide_dir / "validation" / "validation"
    nested_dir.mkdir(parents=True)

    _write_test_png(nested_dir / "nested_dent_01.png")
    _write_test_png(nested_dir / "nested_clear_02.png")

    annos = {
        "nested_dent_01.png": {"name": "nested_dent_01.png", "regions": [{"class": "mop_lom"}]},
        "nested_clear_02.png": {"name": "nested_clear_02.png", "regions": []},
    }
    (vehide_dir / "0Val_via_annos.json").write_text(json.dumps(annos), encoding="utf-8")

    report = asyncio.run(run_vehide_benchmark(dataset_dir=vehide_dir, enable_vlm=False))
    assert report.dataset_dir_present is True
    assert report.matched_local_images == 2
    assert report.evaluated_samples == 2
