from enum import Enum

from pydantic import BaseModel


class PipelineErrorCode(str, Enum):
    INVALID_INPUT = "invalid_input"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    CITATION_INVALID = "citation_invalid"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


class AgentTelemetry(BaseModel):
    agent_name: str
    latency_ms: float = 0.0
    status: str = "ok"
    error_code: PipelineErrorCode | None = None
    error_message: str | None = None


class IngestionIssueCode(str, Enum):
    MISSING_FILE = "missing_file"
    UNREADABLE_FILE = "unreadable_file"
    INVALID_CLAIM_FORMAT = "invalid_claim_format"
    UNSUPPORTED_ATTACHMENT = "unsupported_attachment"


class IngestionIssue(BaseModel):
    code: IngestionIssueCode
    file_path: str
    message: str