"""HTTP request and response schemas for the MVP API contracts."""

import unicodedata
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import DocumentMetadata, DocumentVersion


class DocumentUploadResponse(BaseModel):
    """Envelope for an accepted document upload."""

    document_id: str = Field(min_length=1, max_length=128)
    version_id: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1)
    status: DocumentStatus
    created_at: datetime


class DocumentStatusResponse(BaseModel):
    """Document metadata and the processing state of its latest version."""

    document_id: str = Field(min_length=1, max_length=128)
    metadata: DocumentMetadata
    latest_version: DocumentVersion


class QuestionRequest(BaseModel):
    """Question submitted to the synchronous query endpoint."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question must contain non-whitespace characters")
        if any(unicodedata.category(char).startswith("C") for char in value):
            raise ValueError("question must not contain control characters")
        return value
