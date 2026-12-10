"""Tests unitaires pour ImageAgent — SVG sample-claim, JPG/PNG/VehiDE et low_quality (Carte 5)."""

from __future__ import annotations

import asyncio
import json
import struct
import zlib
from pathlib import Path
from typing import Any

from vericlaim.agents.image_agent import ImageAgent
from vericlaim.ingestion.loaders import load_claim_file, load_claims_batch
from vericlaim.schemas.claim import Attachment, AttachmentType, ClaimInput
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceStore, SourceType

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = REPO_ROOT / "data" / "sample-claim"
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic-dataset"


def _build_valid_png(width: int = 128, height: int = 128, uniform: bool = False) -> bytes:
    """Génère un vrai PNG RGB valide en Python pur (sans dépendre de Pillow)."""
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # filter type 0
        for x in range(width):
            if uniform:
                raw_rows.extend((120, 120, 120))
            else:
                raw_rows.extend(((x * 2) % 256, (y * 2) % 256, ((x + y) * 3) % 256))

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=1)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def test_image_agent_sample_claim_matches_expected_evidence_store() -> None:
    claim = load_claim_file(SAMPLE_DIR / "claim.json")
    expected = json.loads((SAMPLE_DIR / "expected-evidence-store.json").read_text(encoding="utf-8"))
    expected_images = {
        ev["evidence_id"]: ev for ev in expected["evidences"] if ev["source_type"] == "image"
    }

    output = asyncio.run(ImageAgent(enable_vlm=False).extract(claim))

    assert output.error_codes == []
    assert len(output.evidences) == 3

    by_id = {ev.evidence_id: ev for ev in output.evidences}
    assert set(by_id.keys()) == set(expected_images.keys())

    for ev_id, exp in expected_images.items():
        actual = by_id[ev_id]
        assert actual.source_type == SourceType.IMAGE
        assert actual.source_ref == exp["source_ref"]
        assert actual.attributes == exp["attributes"]
        assert actual.confidence == exp["confidence"]

    # Validation stricte EvidenceStore
    store = EvidenceStore(claim_id=claim.claim_id, evidences=output.evidences)
    assert len(store.by_source_type(SourceType.IMAGE)) == 3


def test_image_agent_on_synthetic_dataset_claims() -> None:
    claims = load_claims_batch(SYNTHETIC_DIR / "claims.json")
    agent = ImageAgent(enable_vlm=False)

    results = {claim.claim_id: asyncio.run(agent.extract(claim)) for claim in claims}

    # CLM-SYN-001 & CLM-SYN-003 : damage-left-side.svg -> moderate
    assert results["CLM-SYN-001"].evidences[0].attributes == {
        "zone": "portiere avant gauche",
        "severity": "moderate",
    }
    assert results["CLM-SYN-003"].evidences[0].attributes == {
        "zone": "portiere avant gauche",
        "severity": "moderate",
    }

    # CLM-SYN-002 : damage-front-bumper.svg -> none
    assert results["CLM-SYN-002"].evidences[0].attributes == {
        "zone": "pare-chocs avant",
        "severity": "none",
    }

    # CLM-SYN-004 : pas d'image attachée -> pas d'erreur bloquante
    assert results["CLM-SYN-004"].evidences == []
    assert results["CLM-SYN-004"].error_codes == []


def test_image_agent_raster_png_local_fallback_and_vlm_mode(tmp_path: Path) -> None:
    photo = tmp_path / "vehide_front_bumper_damage.png"
    photo_bytes = _build_valid_png(128, 128, uniform=False)
    photo.write_bytes(photo_bytes)

    claim = ClaimInput(
        claim_id="CLM-VEHIDE-001",
        policy_id="POL-SYN-AUTO-001",
        incident_date="2026-11-18",
        incident_description="Choc avant",
        attachments=[
            Attachment(
                raw_path=photo.name,
                resolved_path=photo,
                file_type=AttachmentType.IMAGE,
                exists=True,
                is_readable=True,
                size_bytes=len(photo_bytes),
            )
        ],
    )

    # 1. Mode fallback CV local (hors-ligne)
    local_out = asyncio.run(ImageAgent(enable_vlm=False).extract(claim))
    assert local_out.error_codes == []
    assert len(local_out.evidences) == 1
    ev_local = local_out.evidences[0]
    assert ev_local.source_type == SourceType.IMAGE
    assert ev_local.attributes is not None
    assert ev_local.attributes["zone"] == "pare-chocs avant"
    assert ev_local.attributes["analysis_mode"] == "local_cv_fallback"

    # 2. Mode VLM injecté
    async def fake_vlm(_p: Path, _b: bytes, _m: str) -> dict[str, Any]:
        return {
            "zone": "pare-chocs avant",
            "severity": "severe",
            "confidence": 0.93,
            "summary": "Enfoncement severe visible sur le pare-chocs avant.",
        }

    vlm_out = asyncio.run(ImageAgent(vlm_analyzer=fake_vlm).extract(claim))
    assert vlm_out.error_codes == []
    assert vlm_out.evidences[0].attributes["severity"] == "severe"
    assert vlm_out.evidences[0].attributes["analysis_mode"] == "vlm"
    assert vlm_out.evidences[0].confidence == 0.93

    # 3. Fallback propre si le VLM échoue
    async def failing_vlm(_p: Path, _b: bytes, _m: str) -> dict[str, Any]:
        raise RuntimeError("API timeout")

    fallback_out = asyncio.run(ImageAgent(vlm_analyzer=failing_vlm).extract(claim))
    assert fallback_out.error_codes == []
    assert len(fallback_out.evidences) == 1
    assert fallback_out.evidences[0].attributes["analysis_mode"] == "local_cv_fallback"
    assert any("fallback" in w.lower() for w in fallback_out.warnings)


def test_image_agent_detects_corrupted_low_res_and_missing_images(tmp_path: Path) -> None:
    # 1. JPG corrompu -> low_quality
    bad_jpg = tmp_path / "corrupt.jpg"
    bad_jpg.write_bytes(b"NOT_A_REAL_JPEG_CONTENT_123456")
    claim_bad = ClaimInput(
        claim_id="CLM-IMG-BAD",
        policy_id="POL-001",
        attachments=[
            Attachment(
                raw_path="corrupt.jpg",
                resolved_path=bad_jpg,
                file_type=AttachmentType.IMAGE,
                exists=True,
                is_readable=True,
                size_bytes=bad_jpg.stat().st_size,
            )
        ],
    )
    res_bad = asyncio.run(ImageAgent(enable_vlm=False).extract(claim_bad))
    assert PipelineErrorCode.LOW_QUALITY in res_bad.error_codes
    assert res_bad.evidences == []

    # 2. SVG XML cassé -> low_quality
    bad_svg = tmp_path / "broken.svg"
    bad_svg.write_text("<svg><unclosed>", encoding="utf-8")
    claim_svg = ClaimInput(
        claim_id="CLM-SVG-BAD",
        policy_id="POL-001",
        attachments=[
            Attachment(
                raw_path="broken.svg",
                resolved_path=bad_svg,
                file_type=AttachmentType.IMAGE,
                exists=True,
                is_readable=True,
                size_bytes=bad_svg.stat().st_size,
            )
        ],
    )
    res_svg = asyncio.run(ImageAgent(enable_vlm=False).extract(claim_svg))
    assert PipelineErrorCode.LOW_QUALITY in res_svg.error_codes

    # 3. PNG trop petit (16x16) -> low_quality
    tiny_png = tmp_path / "tiny.png"
    tiny_bytes = _build_valid_png(16, 16, uniform=False)
    tiny_png.write_bytes(tiny_bytes)
    claim_tiny = ClaimInput(
        claim_id="CLM-IMG-TINY",
        policy_id="POL-001",
        attachments=[
            Attachment(
                raw_path="tiny.png",
                resolved_path=tiny_png,
                file_type=AttachmentType.IMAGE,
                exists=True,
                is_readable=True,
                size_bytes=len(tiny_bytes),
            )
        ],
    )
    res_tiny = asyncio.run(ImageAgent(enable_vlm=False).extract(claim_tiny))
    assert PipelineErrorCode.LOW_QUALITY in res_tiny.error_codes

    # 4. Image manquante -> extraction_failed
    missing_img = tmp_path / "missing.png"
    claim_missing = ClaimInput(
        claim_id="CLM-IMG-MISSING",
        policy_id="POL-001",
        attachments=[
            Attachment(
                raw_path="missing.png",
                resolved_path=missing_img,
                file_type=AttachmentType.IMAGE,
                exists=False,
                is_readable=False,
                size_bytes=0,
            )
        ],
    )
    res_missing = asyncio.run(ImageAgent(enable_vlm=False).extract(claim_missing))
    assert PipelineErrorCode.EXTRACTION_FAILED in res_missing.error_codes