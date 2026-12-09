"""Validation JSON Schema officielle contre `contracts/evidence-store.schema.json` (Youssef — Carte 2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vericlaim.config import get_settings
from vericlaim.schemas.evidence_store import EvidenceStore


class EvidenceStoreValidationError(ValueError):
    """Erreur levée lorsqu'un EvidenceStore viole le contrat JSON Schema ou Pydantic."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        message = "EvidenceStore validation failed: " + "; ".join(errors)
        super().__init__(message)


class SchemaValidationResult(BaseModel):
    """Résultat structuré de validation du contrat EvidenceStore."""

    model_config = ConfigDict(extra="forbid")

    is_valid: bool
    errors: list[str] = Field(default_factory=list)
    evidence_store: EvidenceStore | None = None


def load_evidence_store_schema(schema_path: Path | None = None) -> dict[str, Any]:
    """Charge le schéma JSON officiel `contracts/evidence-store.schema.json`."""
    resolved = schema_path or get_settings().evidence_schema_path
    return json.loads(resolved.read_text(encoding="utf-8"))


def _format_jsonschema_error(err: Any) -> str:
    path = ".".join(str(part) for part in err.absolute_path) or "$"
    return f"{path}: {err.message}"


def validate_evidence_store(
    payload: dict[str, Any] | EvidenceStore,
    *,
    schema_path: Path | None = None,
    raise_on_error: bool = False,
) -> SchemaValidationResult:
    """Valide un EvidenceStore contre le JSON Schema Draft 2020-12 et le modèle Pydantic."""
    if isinstance(payload, EvidenceStore):
        raw_dict = payload.to_contract_dict()
    elif isinstance(payload, dict):
        raw_dict = payload
    else:
        errors = [f"$: expected dict or EvidenceStore, got {type(payload).__name__}"]
        if raise_on_error:
            raise EvidenceStoreValidationError(errors)
        return SchemaValidationResult(is_valid=False, errors=errors)

    schema = load_evidence_store_schema(schema_path)
    validator = Draft202012Validator(schema)
    schema_errors = sorted(validator.iter_errors(raw_dict), key=lambda e: list(e.absolute_path))
    errors = [_format_jsonschema_error(err) for err in schema_errors]

    store: EvidenceStore | None = None
    if not errors:
        try:
            store = EvidenceStore.model_validate(raw_dict)
        except ValidationError as exc:
            errors = [
                f"{'.'.join(str(loc) for loc in err['loc']) or '$'}: {err['msg']}"
                for err in exc.errors()
            ]

    is_valid = len(errors) == 0
    if not is_valid and raise_on_error:
        raise EvidenceStoreValidationError(errors)

    return SchemaValidationResult(
        is_valid=is_valid,
        errors=errors,
        evidence_store=store if is_valid else None,
    )
