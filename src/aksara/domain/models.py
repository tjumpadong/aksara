"""Shared domain models for Aksara contracts.

The models are single-tenant by design and carry no provider SDK types.
Identifiers are opaque, stable strings so that storage and search adapters can
use UUIDs or another provider-supported key without changing the contract.
"""

from datetime import date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aksara.domain.enums import (
    AnswerDisposition,
    Classification,
    DocumentFormat,
    DocumentLanguage,
    DocumentStatus,
)

Identifier = Annotated[str, Field(min_length=1, max_length=128)]


class VersionFailure(BaseModel):
    """Client-safe reason why a document version failed ingestion."""

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=500)


class DocumentMetadata(BaseModel):
    """Required metadata captured for every document submission."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=500)
    owner: str = Field(min_length=1, max_length=200)
    department: str = Field(min_length=1, max_length=200)
    classification: Classification
    language: DocumentLanguage
    effective_from: date
    effective_to: date | None = None
    source_reference: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def _validate_effective_dates(self) -> Self:
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be on or after effective_from")
        return self


class Document(BaseModel):
    """Logical document identity and its current metadata snapshot."""

    document_id: Identifier
    metadata: DocumentMetadata
    latest_version: int = Field(ge=1)
    latest_version_id: Identifier
    created_at: datetime
    updated_at: datetime


class DocumentVersion(BaseModel):
    """One immutable document version and its lifecycle state."""

    version_id: Identifier
    document_id: Identifier
    version: int = Field(ge=1)
    status: DocumentStatus
    metadata: DocumentMetadata
    format: DocumentFormat
    media_type: str = Field(min_length=1, max_length=100)
    original_filename: str = Field(min_length=1, max_length=512)
    size_bytes: int = Field(ge=0)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime
    indexed_at: datetime | None = None
    failure: VersionFailure | None = None


class DocumentChunk(BaseModel):
    """Retrieval unit with document and location provenance."""

    chunk_id: Identifier
    document_id: Identifier
    version_id: Identifier
    version: int = Field(ge=1)
    ordinal: int = Field(ge=0)
    text: str = Field(min_length=1)
    language: DocumentLanguage
    section_path: list[str] = Field(default_factory=list)
    page: int | None = Field(default=None, ge=1)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=1)
    token_count: int = Field(ge=1)
    pipeline_version: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _validate_offsets(self) -> Self:
        if self.end_offset <= self.start_offset:
            raise ValueError("end_offset must be greater than start_offset")
        return self


class UserContext(BaseModel):
    """Authenticated caller context derived from trusted identity claims."""

    model_config = ConfigDict(extra="forbid")

    principal_id: Identifier
    roles: frozenset[str] = Field(default_factory=frozenset)
    groups: frozenset[str] = Field(default_factory=frozenset)
    department: str | None = Field(default=None, min_length=1, max_length=200)


class SearchResult(BaseModel):
    """One authorized, ranked retrieval candidate."""

    chunk: DocumentChunk
    document_metadata: DocumentMetadata
    score: float
    rank: int = Field(ge=1)


class RetrievedContext(BaseModel):
    """Evidence assembled for generation within a token budget."""

    question: str = Field(min_length=1, max_length=2000)
    results: list[SearchResult] = Field(default_factory=list)
    token_count: int = Field(ge=0)
    truncated: bool = False
    degraded: bool = False


class Citation(BaseModel):
    """Validated reference to a retrieved chunk supporting an answer."""

    citation_id: Identifier
    document_id: Identifier
    version_id: Identifier
    version: int = Field(ge=1)
    chunk_id: Identifier
    document_title: str = Field(min_length=1, max_length=500)
    section_path: list[str] = Field(default_factory=list)
    page: int | None = Field(default=None, ge=1)
    effective_from: date
    deep_link: str | None = Field(default=None, max_length=2000)


class Answer(BaseModel):
    """Final grounded answer or abstention returned to the client."""

    text: str = Field(min_length=1)
    disposition: AnswerDisposition
    citations: list[Citation] = Field(default_factory=list)
    language: DocumentLanguage
    model_id: str = Field(min_length=1, max_length=200)
    prompt_version: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _validate_abstention_citations(self) -> Self:
        if self.disposition is AnswerDisposition.ABSTAINED and self.citations:
            raise ValueError("abstained answers must not include citations")
        return self
