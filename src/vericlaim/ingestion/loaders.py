import json
from pathlib import Path
from typing import Any

from vericlaim.ingestion.classifier import classify_attachment
from vericlaim.ingestion.validator import validate_attachment_file
from vericlaim.schemas.claim import Attachment, ClaimInput, PolicyInput
from vericlaim.schemas.errors import IngestionIssue, IngestionIssueCode


def _parse_single_claim(raw: dict[str, Any], base_dir: Path) -> ClaimInput:
    """Transforme un dictionnaire brut en ClaimInput normalisé et valide ses pièces."""
    incident = raw.get("incident", {})
    policy = raw.get("policy", {})
    parsed_policy = (
        PolicyInput.model_validate(policy)
        if isinstance(policy, dict) and policy.get("policy_id")
        else None
    )

    policy_id = raw.get("policy_id") or policy.get("policy_id", "UNKNOWN-POLICY")
    amount = raw.get("estimated_amount_eur") or incident.get("estimated_amount_eur", 0.0)

    attachments: list[Attachment] = []
    issues: list[IngestionIssue] = []

    for item in raw.get("attachments", []):
        if isinstance(item, str):
            raw_path, declared_type = item, None
        else:
            raw_path, declared_type = item.get("path", ""), item.get("type")

        resolved = (base_dir / raw_path).resolve()
        file_type = classify_attachment(raw_path, declared_type)

        att = Attachment(
            raw_path=raw_path,
            resolved_path=resolved,
            file_type=file_type,
        )
        issue = validate_attachment_file(att)
        if issue:
            issues.append(issue)

        attachments.append(att)

    if not incident.get("description"):
        issues.append(
            IngestionIssue(
                code=IngestionIssueCode.INVALID_CLAIM_FORMAT,
                file_path="claim.json",
                message="Description du sinistre manquante.",
            )
        )

    return ClaimInput(
        claim_id=raw["claim_id"],
        policy_id=policy_id,
        domain=raw.get("domain", "auto"),
        incident_date=incident.get("date", ""),
        incident_type=incident.get("type", "collision"),
        incident_description=incident.get("description", ""),
        incident_location=incident.get("location"),
        declared_at=raw.get("declared_at"),
        estimated_amount_eur=float(amount),
        policy=parsed_policy,
        attachments=attachments,
        issues=issues,
        raw_data=raw,
    )


def load_claim_file(json_path: str | Path) -> ClaimInput:
    """Charge un fichier JSON contenant un seul sinistre (ex: data/sample-claim/claim.json)."""
    path = Path(json_path).resolve()
    data = json.loads(path.read_text(encoding="utf-8"))
    return _parse_single_claim(data, base_dir=path.parent)


def load_claims_batch(json_path: str | Path) -> list[ClaimInput]:
    """Charge un fichier JSON contenant une liste de sinistres (ex: data/synthetic-dataset/claims.json)."""
    path = Path(json_path).resolve()
    items = json.loads(path.read_text(encoding="utf-8"))
    return [_parse_single_claim(item, base_dir=path.parent) for item in items]