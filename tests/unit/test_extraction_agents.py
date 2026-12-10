"""Tests unitaires pour FormAgent et DocAgent (Carte 4)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from vericlaim.agents.doc_agent import DocAgent, parse_repair_document
from vericlaim.agents.form_agent import FormAgent
from vericlaim.schemas.claim import Attachment, AttachmentType, ClaimInput
from vericlaim.schemas.errors import PipelineErrorCode
from vericlaim.schemas.evidence_store import EvidenceStore, SourceType

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = REPO_ROOT / "data" / "sample-claim"
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic-dataset"


def _build_minimal_pdf(lines: list[str]) -> bytes:
    """Construit un vrai PDF 1 page minimal lisible par pypdf sans dépendance externe."""
    escaped = [
        line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for line in lines
    ]
    ops = ["BT", "/F1 12 Tf", "50 750 Td", "16 TL"]
    for idx, line in enumerate(escaped):
        ops.append(f"({line}) Tj" if idx == 0 else f"T* ({line}) Tj")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    pdf.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


def _load_sample_claim_input() -> ClaimInput:
    raw = json.loads((SAMPLE_DIR / "claim.json").read_text(encoding="utf-8"))
    attachments: list[Attachment] = []
    for item in raw.get("attachments", []):
        resolved = SAMPLE_DIR / item["path"]
        file_type = (
            AttachmentType.PDF
            if item["type"] == "pdf"
            else AttachmentType.IMAGE
            if item["type"] == "image"
            else AttachmentType.UNKNOWN
        )
        attachments.append(
            Attachment(
                raw_path=item["path"],
                resolved_path=resolved,
                file_type=file_type,
                exists=resolved.exists(),
                is_readable=resolved.exists(),
                size_bytes=resolved.stat().st_size if resolved.exists() else 0,
            )
        )

    incident = raw["incident"]
    return ClaimInput(
        claim_id=raw["claim_id"],
        policy_id=raw["policy"]["policy_id"],
        domain=raw.get("domain", "auto"),
        incident_date=incident["date"],
        incident_type=incident.get("type", "collision"),
        incident_description=incident["description"],
        incident_location=incident.get("location"),
        declared_at=raw.get("declared_at"),
        estimated_amount_eur=incident["estimated_amount_eur"],
        attachments=attachments,
        raw_data=raw,
    )


def test_form_agent_sample_claim_matches_expected() -> None:
    claim = _load_sample_claim_input()
    expected = json.loads((SAMPLE_DIR / "expected-evidence-store.json").read_text(encoding="utf-8"))
    expected_date = next(
        ev for ev in expected["evidences"] if ev["evidence_id"] == "ev-form-incident-date"
    )

    output = asyncio.run(FormAgent().extract(claim))

    assert output.error_codes == []
    ids = {ev.evidence_id for ev in output.evidences}
    assert {
        "ev-form-incident-date",
        "ev-form-incident-type",
        "ev-form-incident-description",
        "ev-form-estimated-amount",
    }.issubset(ids)

    date_ev = next(ev for ev in output.evidences if ev.evidence_id == "ev-form-incident-date")
    assert date_ev.source_type == SourceType.FORM
    assert date_ev.source_ref == expected_date["source_ref"]
    assert date_ev.attributes == expected_date["attributes"]
    assert date_ev.confidence == 1.0

    # Validation stricte via EvidenceStore
    store = EvidenceStore(claim_id=claim.claim_id, evidences=output.evidences)
    assert len(store.by_source_type(SourceType.FORM)) == len(output.evidences)


def test_doc_agent_sample_claim_txt_matches_expected() -> None:
    claim = _load_sample_claim_input()
    expected = json.loads((SAMPLE_DIR / "expected-evidence-store.json").read_text(encoding="utf-8"))
    expected_amount = next(
        ev for ev in expected["evidences"] if ev["evidence_id"] == "ev-pdf-estimate-amount"
    )

    output = asyncio.run(DocAgent().extract(claim))

    assert output.error_codes == []
    by_id = {ev.evidence_id: ev for ev in output.evidences}
    assert "ev-pdf-estimate-amount" in by_id
    assert "ev-pdf-estimate-date" in by_id
    assert "ev-pdf-estimate-zone" in by_id
    assert "ev-pdf-estimate-ref" in by_id

    amount_ev = by_id["ev-pdf-estimate-amount"]
    assert amount_ev.source_type == SourceType.PDF
    assert amount_ev.source_ref == expected_amount["source_ref"]
    assert amount_ev.attributes is not None
    assert amount_ev.attributes["amount_eur"] == 1850

    assert by_id["ev-pdf-estimate-date"].attributes == {"document_date": "2026-11-18"}
    assert by_id["ev-pdf-estimate-zone"].attributes["zone"] == "aile avant gauche et portiere avant gauche"
    assert by_id["ev-pdf-estimate-ref"].attributes == {"reference": "DEV-001"}


def test_doc_agent_reads_real_pdf_via_pypdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "devis-garage.pdf"
    pdf_bytes = _build_minimal_pdf(
        [
            "DEVIS DE REPARATION AUTOMOBILE",
            "Reference: DEV-PDF-042",
            "Zone: pare-chocs avant et aile droite",
            "Montant total TTC: 2450.50 EUR",
            "Date du devis: 20/11/2026",
        ]
    )
    pdf_path.write_bytes(pdf_bytes)

    claim = ClaimInput(
        claim_id="CLM-PDF-TEST",
        policy_id="POL-SYN-001",
        incident_date="2026-11-19",
        incident_description="Choc avant droit",
        estimated_amount_eur=2450.50,
        attachments=[
            Attachment(
                raw_path="devis-garage.pdf",
                resolved_path=pdf_path,
                file_type=AttachmentType.PDF,
                exists=True,
                is_readable=True,
                size_bytes=len(pdf_bytes),
            )
        ],
    )

    output = asyncio.run(DocAgent().extract(claim))

    assert output.error_codes == []
    by_id = {ev.evidence_id: ev for ev in output.evidences}
    assert by_id["ev-pdf-estimate-amount"].attributes["amount_eur"] == 2450.5
    assert by_id["ev-pdf-estimate-date"].attributes["document_date"] == "2026-11-20"
    assert "pare-chocs avant" in by_id["ev-pdf-estimate-zone"].attributes["zone"]
    assert by_id["ev-pdf-estimate-ref"].attributes["reference"] == "DEV-PDF-042"


def test_doc_agent_handles_corrupted_empty_and_missing_files(tmp_path: Path) -> None:
    # 1. PDF corrompu
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nNOT_A_VALID_PDF_STREAM\x00\xff")
    claim_corrupt = ClaimInput(
        claim_id="CLM-CORRUPT",
        policy_id="POL-SYN-001",
        incident_date="2026-11-17",
        incident_description="Choc lateral",
        attachments=[
            Attachment(
                raw_path="corrupt.pdf",
                resolved_path=bad_pdf,
                file_type=AttachmentType.PDF,
                exists=True,
                is_readable=True,
                size_bytes=bad_pdf.stat().st_size,
            )
        ],
    )
    res_corrupt = asyncio.run(DocAgent().extract(claim_corrupt))
    assert PipelineErrorCode.LOW_QUALITY in res_corrupt.error_codes
    assert res_corrupt.evidences == []

    # 2. Fichier texte vide
    empty_txt = tmp_path / "empty.txt"
    empty_txt.write_text("   \n\t ", encoding="utf-8")
    claim_empty = ClaimInput(
        claim_id="CLM-EMPTY",
        policy_id="POL-SYN-001",
        incident_date="2026-11-17",
        incident_description="Choc lateral",
        attachments=[
            Attachment(
                raw_path="empty.txt",
                resolved_path=empty_txt,
                file_type=AttachmentType.TEXT,
                exists=True,
                is_readable=True,
                size_bytes=empty_txt.stat().st_size,
            )
        ],
    )
    res_empty = asyncio.run(DocAgent().extract(claim_empty))
    assert PipelineErrorCode.LOW_QUALITY in res_empty.error_codes

    # 3. Fichier manquant
    missing_path = tmp_path / "missing-estimate.pdf"
    claim_missing = ClaimInput(
        claim_id="CLM-MISSING",
        policy_id="POL-SYN-001",
        incident_date="2026-11-17",
        incident_description="Choc lateral",
        attachments=[
            Attachment(
                raw_path="missing-estimate.pdf",
                resolved_path=missing_path,
                file_type=AttachmentType.PDF,
                exists=False,
                is_readable=False,
                size_bytes=0,
            )
        ],
    )
    res_missing = asyncio.run(DocAgent().extract(claim_missing))
    assert PipelineErrorCode.EXTRACTION_FAILED in res_missing.error_codes
    assert res_missing.evidences == []


def test_form_agent_missing_fields_flags_low_quality() -> None:
    claim = ClaimInput(
        claim_id="CLM-INCOMPLETE",
        policy_id="POL-SYN-001",
        incident_date="",
        incident_description="",
    )
    res = asyncio.run(FormAgent().extract(claim))
    assert PipelineErrorCode.LOW_QUALITY in res.error_codes


def test_agents_on_synthetic_dataset_claims() -> None:
    """Vérifie que FormAgent et DocAgent tournent sans crash sur tous les cas de synthetic-dataset."""
    claims_file = SYNTHETIC_DIR / "claims.json"
    assert claims_file.exists(), "data/synthetic-dataset/claims.json introuvable"

    try:
        from vericlaim.ingestion.loaders import load_synthetic_claims

        claims = load_synthetic_claims()
    except (ImportError, AttributeError):
        raw_payload = json.loads(claims_file.read_text(encoding="utf-8"))
        raw_list = raw_payload if isinstance(raw_payload, list) else raw_payload.get("claims", [])
        claims = []
        for item in raw_list:
            incident = item.get("incident", {}) if isinstance(item.get("incident"), dict) else {}
            policy = item.get("policy", {}) if isinstance(item.get("policy"), dict) else {}
            claims.append(
                ClaimInput(
                    claim_id=item["claim_id"],
                    policy_id=item.get("policy_id") or policy.get("policy_id", "POL-UNKNOWN"),
                    domain=item.get("domain", "auto"),
                    incident_date=item.get("incident_date") or incident.get("date", ""),
                    incident_type=item.get("incident_type") or incident.get("type", "collision"),
                    incident_description=item.get("incident_description")
                    or incident.get("description", ""),
                    estimated_amount_eur=float(
                        item.get("estimated_amount_eur")
                        or incident.get("estimated_amount_eur", 0.0)
                    ),
                    raw_data=item,
                )
            )

    assert len(claims) >= 4
    form_agent = FormAgent()
    doc_agent = DocAgent()

    for claim in claims:
        form_out = asyncio.run(form_agent.extract(claim))
        doc_out = asyncio.run(doc_agent.extract(claim))
        assert len(form_out.evidences) >= 1
        # Vérifie que la fusion des preuves passe la validation stricte EvidenceStore
        store = EvidenceStore(
            claim_id=claim.claim_id,
            evidences=form_out.evidences + doc_out.evidences,
        )
        assert store.claim_id == claim.claim_id


def test_parse_repair_document_french_formats() -> None:
    text = (
        "FACTURE GARAGE AUTO\n"
        "Référence : FAC-990\n"
        "Zone réparée : pare-chocs arrière\n"
        "Total TTC : 1 420,75 €\n"
        "Date facture : 05/12/2026\n"
    )
    parsed = parse_repair_document(text)
    assert parsed.reference == "FAC-990"
    assert parsed.zone == "pare-chocs arriere"
    assert parsed.amount_eur == 1420.75
    assert parsed.document_date == "2026-12-05"