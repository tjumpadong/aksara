"""HTTP request and response schemas for the MVP API contracts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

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
