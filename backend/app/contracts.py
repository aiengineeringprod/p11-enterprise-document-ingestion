"""Versioned API and domain contracts. Extra fields are rejected everywhere."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

TENANT_PATTERN = r"^[A-Za-z0-9._-]+$"
MAX_TEXT_CHARS = 512 * 1024


class Classification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


# Ordered from least to most sensitive. Index comparison is the access rule.
CLASS_ORDER: tuple[Classification, ...] = tuple(Classification)

Role = Literal["reader", "contributor", "steward"]
ROLE_CLEARANCE: dict[str, Classification] = {
    "reader": Classification.INTERNAL,
    "contributor": Classification.CONFIDENTIAL,
    "steward": Classification.RESTRICTED,
}
WRITE_ROLES = frozenset({"contributor", "steward"})


def at_most(clearance: Classification) -> list[str]:
    """Classification values a clearance may read (least sensitive first)."""
    return [c.value for c in CLASS_ORDER[: CLASS_ORDER.index(clearance) + 1]]


def max_classification(*values: Classification | None) -> Classification:
    present = [v for v in values if v is not None]
    return max(present, key=CLASS_ORDER.index) if present else Classification.PUBLIC


def within_clearance(value: str | Classification, clearance: Classification) -> bool:
    return CLASS_ORDER.index(Classification(value)) <= CLASS_ORDER.index(clearance)


class DomainError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class PipelineFailure(Exception):
    """A stage failed with a stable, actionable code. status is the job terminal state."""

    def __init__(self, code: str, message: str, status: str = "failed"):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str = Field(min_length=1, max_length=80, pattern=TENANT_PATTERN)
    caller_id: str = Field(min_length=1, max_length=80, pattern=TENANT_PATTERN)
    role: Role


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str


class DocumentSubmission(BaseModel):
    """Paste-in document. Multipart uploads use the same metadata as form fields."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "tenant_id": "learning-lab",
                    "caller_id": "local-engineer",
                    "purpose": "Load the policy handbook for retrieval",
                    "classification": "internal",
                    "filename": "leave-policy.md",
                    "text": "# Leave policy\n\nEmployees accrue 1.5 days per month.",
                }
            ]
        },
    )
    tenant_id: str = Field(min_length=1, max_length=80, pattern=TENANT_PATTERN)
    caller_id: str = Field(min_length=1, max_length=80, pattern=TENANT_PATTERN)
    purpose: str = Field(min_length=5, max_length=200, description="Why this content is ingested.")
    classification: Classification = Classification.INTERNAL
    filename: str = Field(default="pasted-note.txt", min_length=1, max_length=255)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    request_id: str | None = Field(default=None, max_length=64)

    @field_validator("text")
    @classmethod
    def no_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("NUL characters are not accepted")
        return value


class StageView(BaseModel):
    name: str
    status: Literal["pending", "running", "completed", "skipped", "failed"]
    duration_ms: int | None = None
    detail: str = ""


JobStatus = Literal[
    "queued", "running", "completed", "failed", "timed_out", "cancelled", "unknown_outcome"
]


class IngestionJobView(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "7b1c0e7e-3f1a-4d52-9d1e-2a0d5d1f8c11",
                    "status": "completed",
                    "outcome": "created",
                    "filename": "leave-policy.md",
                    "classification": "internal",
                    "chunk_count": 1,
                    "stages": [
                        {
                            "name": "load",
                            "status": "completed",
                            "duration_ms": 1,
                            "detail": "42 bytes",
                        }
                    ],
                }
            ]
        }
    )
    id: str
    tenant_id: str
    caller_id: str
    purpose: str
    status: JobStatus
    outcome: Literal["created", "unchanged"] | None = None
    filename: str
    classification: Classification
    content_hash: str | None = None
    document_id: str | None = None
    chunk_count: int = 0
    pii_kinds: list[str] = []
    error_code: str | None = None
    stages: list[StageView]
    cancel_requested: bool
    trace_id: str
    created_at: datetime
    updated_at: datetime
    evidence_reference: str


class DocumentSummary(BaseModel):
    id: str
    filename: str
    classification: Classification
    content_hash: str
    chunk_count: int
    pii_kinds: list[str]
    embedding_model: str
    created_at: datetime


class ChunkPreview(BaseModel):
    chunk_index: int
    char_count: int
    classification: Classification
    pii_kinds: list[str]
    preview: str = Field(description="First 160 characters of the redacted chunk text.")


class DocumentDetail(DocumentSummary):
    chunks: list[ChunkPreview]


class SearchRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"query": "How is annual leave accrued?", "top_k": 3}]},
    )
    query: str = Field(min_length=3, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)


class SearchHit(BaseModel):
    document_id: str
    filename: str
    chunk_index: int
    classification: Classification
    score: float = Field(description="Cosine similarity, 1 is identical direction.")
    preview: str


class SearchResponse(BaseModel):
    clearance: Classification
    hits: list[SearchHit]
