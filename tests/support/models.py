from dataclasses import dataclass
from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.models import (
    Document,
    DocumentMetadata,
    DocumentVersion,
    SearchResult,
    VersionFailure,
)
from aksara.interfaces.embeddings import EmbeddingResult
from aksara.interfaces.search import SearchQuery


class FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DocumentFixtureEntry(FixtureModel):
    fixture_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    status: DocumentStatus
    metadata: DocumentMetadata
    format: DocumentFormat
    original_filename: str = Field(min_length=1)
    created_at: datetime
    indexed_at: datetime | None = None
    failure: VersionFailure | None = None


class DocumentCatalog(FixtureModel):
    fixtures: tuple[DocumentFixtureEntry, ...]

    @model_validator(mode="after")
    def _validate_unique_identifiers(self) -> Self:
        fixture_ids = [entry.fixture_id for entry in self.fixtures]
        if len(set(fixture_ids)) != len(fixture_ids):
            raise ValueError("document fixture ids must be unique")
        version_ids = [entry.version_id for entry in self.fixtures]
        if len(set(version_ids)) != len(version_ids):
            raise ValueError("document fixture version ids must be unique")
        document_versions = [(entry.document_id, entry.version) for entry in self.fixtures]
        if len(set(document_versions)) != len(document_versions):
            raise ValueError("document fixture versions must be unique per document")
        return self


@dataclass(frozen=True, slots=True)
class DocumentFixture:
    fixture_id: str
    document: Document
    version: DocumentVersion
    content: bytes


class EmbeddingFixture(FixtureModel):
    chunk_ids: tuple[str, ...] = Field(min_length=1)
    embedding_result: EmbeddingResult

    @model_validator(mode="after")
    def _validate_vectors(self) -> Self:
        if len(set(self.chunk_ids)) != len(self.chunk_ids):
            raise ValueError("embedding fixture chunk ids must be unique")
        vectors = self.embedding_result.vectors
        if len(vectors) != len(self.chunk_ids):
            raise ValueError("embedding fixture must have one vector per chunk id")
        if any(len(vector) != self.embedding_result.dimensions for vector in vectors):
            raise ValueError("every embedding vector must match dimensions")
        return self


class SearchCaseFixture(FixtureModel):
    query: SearchQuery
    results: tuple[SearchResult, ...] = ()
    relevance_threshold: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_results(self) -> Self:
        ranks = tuple(result.rank for result in self.results)
        if ranks != tuple(range(1, len(self.results) + 1)):
            raise ValueError("search fixture ranks must be sequential starting at 1")
        chunk_ids = [result.chunk.chunk_id for result in self.results]
        if len(set(chunk_ids)) != len(chunk_ids):
            raise ValueError("search fixture results must not repeat a chunk id")
        return self
