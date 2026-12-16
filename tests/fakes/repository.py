from datetime import datetime

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import Document, DocumentVersion, VersionFailure
from tests.support.errors import (
    DocumentRepositoryError,
    DuplicateDocumentVersionError,
)


class MockDocumentRepository:
    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self._documents: dict[str, Document] = {}
        self._versions: dict[str, DocumentVersion] = {}
        self._version_ids_by_document: dict[str, list[str]] = {}
        self._fail_with = fail_with

    def _raise_if_failing(self) -> None:
        if self._fail_with is not None:
            raise self._fail_with

    async def create_document(
        self,
        document: Document,
        version: DocumentVersion,
    ) -> None:
        self._raise_if_failing()
        if version.document_id != document.document_id:
            raise DocumentRepositoryError(
                f"version {version.version_id} does not belong to document {document.document_id}"
            )
        if (
            version.version_id != document.latest_version_id
            or version.version != document.latest_version
        ):
            raise DocumentRepositoryError(
                "initial version must match the document latest version pointer"
            )
        if document.document_id in self._documents or version.version_id in self._versions:
            raise DuplicateDocumentVersionError(
                f"document {document.document_id} or version {version.version_id} already exists"
            )
        self._documents[document.document_id] = document.model_copy(deep=True)
        self._versions[version.version_id] = version.model_copy(deep=True)
        self._version_ids_by_document[document.document_id] = [version.version_id]

    async def get_document(self, document_id: str) -> Document | None:
        self._raise_if_failing()
        document = self._documents.get(document_id)
        return None if document is None else document.model_copy(deep=True)

    async def create_version(self, version: DocumentVersion) -> None:
        self._raise_if_failing()
        parent = self._documents.get(version.document_id)
        if parent is None:
            raise DocumentRepositoryError(
                f"cannot create version for unknown document {version.document_id}"
            )
        existing_version = next(
            (
                candidate
                for candidate in self._versions.values()
                if candidate.document_id == version.document_id
                and candidate.version == version.version
            ),
            None,
        )
        if version.version_id in self._versions or existing_version is not None:
            raise DuplicateDocumentVersionError(
                f"version {version.version} already exists for document {version.document_id}"
            )
        self._versions[version.version_id] = version.model_copy(deep=True)
        self._version_ids_by_document.setdefault(version.document_id, []).append(version.version_id)
        if version.version >= parent.latest_version:
            payload = parent.model_dump()
            payload.update(
                {
                    "metadata": version.metadata,
                    "latest_version": version.version,
                    "latest_version_id": version.version_id,
                    "updated_at": version.created_at,
                }
            )
            self._documents[version.document_id] = Document.model_validate(payload)

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        self._raise_if_failing()
        version = self._versions.get(version_id)
        return None if version is None else version.model_copy(deep=True)

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        self._raise_if_failing()
        document = self._documents.get(document_id)
        if document is None:
            return None
        version = self._versions.get(document.latest_version_id)
        return None if version is None else version.model_copy(deep=True)

    async def update_version_status(
        self,
        version_id: str,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> None:
        self._raise_if_failing()
        existing = self._versions.get(version_id)
        if existing is None:
            raise DocumentRepositoryError(f"unknown version {version_id}")
        payload = existing.model_dump()
        payload.update(
            {
                "status": status,
                "indexed_at": indexed_at,
                "failure": failure,
            }
        )
        self._versions[version_id] = DocumentVersion.model_validate(payload)
