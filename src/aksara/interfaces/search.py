"""Search provider interface and its request models."""

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, Field

from aksara.domain.models import (
    DocumentChunk,
    DocumentMetadata,
    SearchResult,
    UserContext,
)


class SearchQuery(BaseModel):
    """Authorized retrieval request."""

    query: str = Field(min_length=1, max_length=2000)
    user_context: UserContext
    limit: int = Field(default=20, ge=1, le=100)


class IndexedChunk(BaseModel):
    """Chunk record written to the search index."""

    chunk: DocumentChunk
    document_metadata: DocumentMetadata
    embedding: list[float] = Field(min_length=1)
    embedding_model_id: str = Field(min_length=1, max_length=200)


class SearchProvider(Protocol):
    """Index chunk records and return authorized, ranked search results."""

    async def index_chunks(self, chunks: Sequence[IndexedChunk]) -> None:
        """Idempotently upsert chunk records keyed by chunk_id."""
        ...

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        """Return at most query.limit results; unauthorized chunks are never returned."""
        ...
