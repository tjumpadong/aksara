"""Text chunker interface and its request model."""

from typing import Protocol

from pydantic import BaseModel, Field

from aksara.domain.enums import DocumentLanguage
from aksara.domain.models import DocumentChunk
from aksara.interfaces.parser import ParsedDocument


class ChunkingRequest(BaseModel):
    """Input passed to a text chunker for one parsed document version."""

    document_id: str = Field(min_length=1, max_length=128)
    version_id: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1)
    parsed: ParsedDocument
    declared_language: DocumentLanguage
    pipeline_version: str = Field(min_length=1, max_length=64)
    max_tokens: int = Field(gt=0)
    overlap_tokens: int = Field(default=0, ge=0)


class TextChunker(Protocol):
    """Split a parsed document into deterministic, provenance-preserving chunks."""

    def chunk(self, request: ChunkingRequest) -> list[DocumentChunk]:
        """Return chunks in reading order for the given document version."""
        ...
