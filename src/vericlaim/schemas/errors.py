from enum import Enum

from pydantic import BaseModel


class PipelineErrorCode(str, Enum):
    INGESTION_ERROR = "ingestion_error"
    VALIDATION_ERROR = "validation_error"
    AGENT_ERROR = "agent_error"
    CITATION_ERROR = "citation_error"
    STORAGE_ERROR = "storage_error"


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