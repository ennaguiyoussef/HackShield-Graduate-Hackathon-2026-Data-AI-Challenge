from pathlib import Path

from vericlaim.ingestion import load_claim_file, load_claims_batch
from vericlaim.schemas.claim import AttachmentType
from vericlaim.schemas.errors import IngestionIssueCode


def test_load_synthetic_claims():
    claims = load_claims_batch("data/synthetic-dataset/claims.json")
    assert len(claims) == 4
    assert claims[0].claim_id == "CLM-SYN-001"
    assert claims[0].policy_id == "POL-SYN-AUTO-001"
    assert len(claims[0].attachments) == 2


def test_missing_attachment_triggers_issue(tmp_path: Path):
    claim_file = tmp_path / "claim.json"
    claim_file.write_text(
        """{
            "claim_id": "CLM-TEST-MISSING",
            "policy_id": "POL-001",
            "incident": { "date": "2026-11-17", "description": "Choc avant" },
            "attachments": ["fichier_inexistant.pdf"]
        }""",
        encoding="utf-8",
    )

    claim = load_claim_file(claim_file)
    assert claim.has_critical_issues is True
    assert claim.issues[0].code == IngestionIssueCode.MISSING_FILE
    assert claim.attachments[0].file_type == AttachmentType.PDF