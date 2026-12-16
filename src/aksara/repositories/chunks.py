"""Chunk persistence protocol kept separate from the frozen DocumentRepository contract."""

from collections.abc import Sequence
from typing import Protocol

from aksara.domain.models import DocumentChunk


class DocumentChunkRepository(Protocol):
    """Persist derived document chunks with version provenance."""

    async def replace_chunks(self, version_id: str, chunks: Sequence[DocumentChunk]) -> None:
        """Atomically replace all chunks for one document version."""
        ...

    async def get_chunk(self, chunk_id: str) -> DocumentChunk | None:
        """Return one chunk or None when it does not exist."""
        ...

    async def list_chunks(self, version_id: str) -> list[DocumentChunk]:
        """Return a version's chunks ordered by ordinal."""
        ...

    async def delete_chunks(self, version_id: str) -> None:
        """Delete all chunks for one document version."""
        ...
