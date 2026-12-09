from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from vericlaim.schemas.errors import IngestionIssue


class AttachmentType(str, Enum):
    IMAGE = "image"
    PDF = "pdf"
    TEXT = "text"
    AUDIO = "audio"
    UNKNOWN = "unknown"


class Attachment(BaseModel):
    raw_path: str
    resolved_path: Path
    file_type: AttachmentType
    exists: bool = False
    is_readable: bool = False
    size_bytes: int = 0


class ClaimInput(BaseModel):
    claim_id: str
    policy_id: str
    domain: str = "auto"
    incident_date: str
    incident_type: str = "collision"
    incident_description: str
    estimated_amount_eur: float = 0.0
    attachments: list[Attachment] = Field(default_factory=list)
    issues: list[IngestionIssue] = Field(default_factory=list)
    raw_data: dict[str, Any] = Field(default_factory=dict)

    @property
    def has_critical_issues(self) -> bool:
        return len(self.issues) > 0