"""Document repository interface."""

from datetime import datetime
from typing import Protocol

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import Document, DocumentVersion, VersionFailure


class DocumentRepository(Protocol):
    """Persist documents, versions, and their lifecycle state."""

    async def create_document(self, document: Document, version: DocumentVersion) -> None:
        """Atomically create a document and its first immutable version."""
        ...

    async def get_document(self, document_id: str) -> Document | None:
        """Return the logical document or None when it does not exist."""
        ...

    async def create_version(self, version: DocumentVersion) -> None:
        """Persist a new version and update the document's latest version pointer."""
        ...

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        """Return one version or None when it does not exist."""
        ...

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        """Return the latest version for a document or None when it does not exist."""
        ...

    async def update_version_status(
        self,
        version_id: str,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> None:
        """Update lifecycle fields without changing immutable content or metadata."""
        ...
