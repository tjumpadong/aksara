from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Self

import psycopg
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.types.json import Jsonb

from aksara.config import Settings
from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.errors import DocumentRepositoryError, DuplicateDocumentVersionError
from aksara.domain.models import (
    Document,
    DocumentChunk,
    DocumentMetadata,
    DocumentVersion,
    VersionFailure,
)
from aksara.repositories.database import PostgresDatabase

_DOCUMENT_COLUMNS = (
    "document_id",
    "title",
    "owner",
    "department",
    "classification",
    "language",
    "effective_from",
    "effective_to",
    "source_reference",
    "latest_version",
    "latest_version_id",
    "created_at",
    "updated_at",
)
_VERSION_COLUMNS = (
    "version_id",
    "document_id",
    "version",
    "status",
    "title",
    "owner",
    "department",
    "classification",
    "language",
    "effective_from",
    "effective_to",
    "source_reference",
    "format",
    "media_type",
    "original_filename",
    "size_bytes",
    "content_hash",
    "created_at",
    "indexed_at",
    "failure_code",
    "failure_message",
)
_CHUNK_COLUMNS = (
    "chunk_id",
    "document_id",
    "version_id",
    "version",
    "ordinal",
    "text",
    "language",
    "section_path",
    "page",
    "start_offset",
    "end_offset",
    "token_count",
    "pipeline_version",
)


_INSERT_DOCUMENT_SQL = (
    "INSERT INTO documents (document_id, title, owner, department, "
    "classification, language, effective_from, effective_to, source_reference, "
    "latest_version, latest_version_id, created_at, updated_at) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_SELECT_DOCUMENT_SQL = (
    "SELECT document_id, title, owner, department, classification, language, "
    "effective_from, effective_to, source_reference, latest_version, "
    "latest_version_id, created_at, updated_at "
    "FROM documents WHERE document_id = %s"
)
_UPDATE_DOCUMENT_SQL = (
    "UPDATE documents SET title = %s, owner = %s, department = %s, "
    "classification = %s, language = %s, effective_from = %s, effective_to = %s, "
    "source_reference = %s, latest_version = %s, latest_version_id = %s, "
    "updated_at = %s WHERE document_id = %s"
)
_INSERT_VERSION_SQL = (
    "INSERT INTO document_versions (version_id, document_id, version, status, "
    "title, owner, department, classification, language, effective_from, "
    "effective_to, source_reference, format, media_type, original_filename, "
    "size_bytes, content_hash, created_at, indexed_at, failure_code, "
    "failure_message) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
    "%s, %s, %s, %s)"
)
_SELECT_VERSION_SQL = (
    "SELECT version_id, document_id, version, status, title, owner, department, "
    "classification, language, effective_from, effective_to, source_reference, "
    "format, media_type, original_filename, size_bytes, content_hash, created_at, "
    "indexed_at, failure_code, failure_message "
    "FROM document_versions WHERE version_id = %s"
)
_SELECT_LATEST_VERSION_SQL = (
    "SELECT v.version_id, v.document_id, v.version, v.status, v.title, v.owner, "
    "v.department, v.classification, v.language, v.effective_from, v.effective_to, "
    "v.source_reference, v.format, v.media_type, v.original_filename, v.size_bytes, "
    "v.content_hash, v.created_at, v.indexed_at, v.failure_code, v.failure_message "
    "FROM document_versions AS v JOIN documents AS d "
    "ON d.document_id = v.document_id AND d.latest_version_id = v.version_id "
    "WHERE d.document_id = %s"
)
_SELECT_LATEST_VERSION_BY_DOCUMENT_SQL = (
    "SELECT v.version_id, v.document_id, v.version, v.status, v.title, v.owner, "
    "v.department, v.classification, v.language, v.effective_from, v.effective_to, "
    "v.source_reference, v.format, v.media_type, v.original_filename, v.size_bytes, "
    "v.content_hash, v.created_at, v.indexed_at, v.failure_code, v.failure_message "
    "FROM document_versions AS v WHERE v.document_id = %s "
    "ORDER BY v.version DESC LIMIT 1"
)
_UPDATE_VERSION_STATUS_SQL = (
    "UPDATE document_versions SET status = %s, indexed_at = %s, "
    "failure_code = %s, failure_message = %s WHERE version_id = %s"
)
_INSERT_CHUNK_SQL = (
    "INSERT INTO document_chunks (chunk_id, document_id, version_id, version, "
    "ordinal, text, language, section_path, page, start_offset, end_offset, "
    "token_count, pipeline_version) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_SELECT_CHUNK_SQL = (
    "SELECT chunk_id, document_id, version_id, version, ordinal, text, language, "
    "section_path, page, start_offset, end_offset, token_count, pipeline_version "
    "FROM document_chunks WHERE chunk_id = %s"
)
_SELECT_CHUNKS_BY_VERSION_SQL = (
    "SELECT chunk_id, document_id, version_id, version, ordinal, text, language, "
    "section_path, page, start_offset, end_offset, token_count, pipeline_version "
    "FROM document_chunks WHERE version_id = %s ORDER BY ordinal ASC"
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _as_optional_utc(value: datetime | None) -> datetime | None:
    return None if value is None else _as_utc(value)


def _metadata_values(metadata: DocumentMetadata) -> tuple[Any, ...]:
    return (
        metadata.title,
        metadata.owner,
        metadata.department,
        metadata.classification.value,
        metadata.language.value,
        metadata.effective_from,
        metadata.effective_to,
        metadata.source_reference,
    )


def _metadata_from_row(row: Mapping[str, Any]) -> DocumentMetadata:
    return DocumentMetadata(
        title=row["title"],
        owner=row["owner"],
        department=row["department"],
        classification=row["classification"],
        language=row["language"],
        effective_from=row["effective_from"],
        effective_to=row["effective_to"],
        source_reference=row["source_reference"],
    )


def _document_from_row(row: Mapping[str, Any]) -> Document:
    return Document(
        document_id=row["document_id"],
        metadata=_metadata_from_row(row),
        latest_version=row["latest_version"],
        latest_version_id=row["latest_version_id"],
        created_at=_as_utc(row["created_at"]),
        updated_at=_as_utc(row["updated_at"]),
    )


def _failure_from_row(row: Mapping[str, Any]) -> VersionFailure | None:
    failure_code = row["failure_code"]
    failure_message = row["failure_message"]
    if failure_code is None and failure_message is None:
        return None
    return VersionFailure(code=failure_code, message=failure_message)


def _version_from_row(row: Mapping[str, Any]) -> DocumentVersion:
    return DocumentVersion(
        version_id=row["version_id"],
        document_id=row["document_id"],
        version=row["version"],
        status=DocumentStatus(row["status"]),
        metadata=_metadata_from_row(row),
        format=DocumentFormat(row["format"]),
        media_type=row["media_type"],
        original_filename=row["original_filename"],
        size_bytes=row["size_bytes"],
        content_hash=row["content_hash"],
        created_at=_as_utc(row["created_at"]),
        indexed_at=_as_optional_utc(row["indexed_at"]),
        failure=_failure_from_row(row),
    )


def _version_values(version: DocumentVersion) -> tuple[Any, ...]:
    failure = version.failure
    return (
        version.version_id,
        version.document_id,
        version.version,
        version.status.value,
        *_metadata_values(version.metadata),
        version.format.value,
        version.media_type,
        version.original_filename,
        version.size_bytes,
        version.content_hash,
        _as_utc(version.created_at),
        _as_optional_utc(version.indexed_at),
        failure.code if failure is not None else None,
        failure.message if failure is not None else None,
    )


def _chunk_from_row(row: Mapping[str, Any]) -> DocumentChunk:
    raw_section_path = row["section_path"]
    section_path = (
        [str(part) for part in raw_section_path] if isinstance(raw_section_path, list) else []
    )
    return DocumentChunk(
        chunk_id=row["chunk_id"],
        document_id=row["document_id"],
        version_id=row["version_id"],
        version=row["version"],
        ordinal=row["ordinal"],
        text=row["text"],
        language=row["language"],
        section_path=section_path,
        page=row["page"],
        start_offset=row["start_offset"],
        end_offset=row["end_offset"],
        token_count=row["token_count"],
        pipeline_version=row["pipeline_version"],
    )


def _chunk_values(chunk: DocumentChunk) -> tuple[Any, ...]:
    return (
        chunk.chunk_id,
        chunk.document_id,
        chunk.version_id,
        chunk.version,
        chunk.ordinal,
        chunk.text,
        chunk.language.value,
        Jsonb(list(chunk.section_path)),
        chunk.page,
        chunk.start_offset,
        chunk.end_offset,
        chunk.token_count,
        chunk.pipeline_version,
    )


class PostgresDocumentRepository:
    def __init__(self, database: PostgresDatabase | str) -> None:
        self._database = (
            database if isinstance(database, PostgresDatabase) else PostgresDatabase(database)
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(PostgresDatabase.from_settings(settings))

    async def create_document(self, document: Document, version: DocumentVersion) -> None:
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
        document_values = (
            document.document_id,
            *_metadata_values(document.metadata),
            document.latest_version,
            document.latest_version_id,
            _as_utc(document.created_at),
            _as_utc(document.updated_at),
        )
        try:
            async with self._database.connection() as conn, conn.transaction():
                await conn.execute(_INSERT_DOCUMENT_SQL, document_values)
                await conn.execute(_INSERT_VERSION_SQL, _version_values(version))
        except UniqueViolation as exc:
            raise DuplicateDocumentVersionError(
                f"document {document.document_id} or version {version.version_id} already exists"
            ) from exc
        except ForeignKeyViolation as exc:
            raise DocumentRepositoryError(
                "document version references an unknown document"
            ) from exc
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to create document") from exc

    async def get_document(self, document_id: str) -> Document | None:
        try:
            async with self._database.connection() as conn:
                cursor = await conn.execute(_SELECT_DOCUMENT_SQL, (document_id,))
                row = await cursor.fetchone()
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to read document") from exc
        return None if row is None else _document_from_row(row)

    async def create_version(self, version: DocumentVersion) -> None:
        try:
            async with self._database.connection() as conn, conn.transaction():
                parent_cursor = await conn.execute(
                    "SELECT latest_version FROM documents WHERE document_id = %s FOR UPDATE",
                    (version.document_id,),
                )
                parent = await parent_cursor.fetchone()
                if parent is None:
                    raise DocumentRepositoryError(
                        f"cannot create version for unknown document {version.document_id}"
                    )
                await conn.execute(_INSERT_VERSION_SQL, _version_values(version))
                if version.version >= int(parent["latest_version"]):
                    await conn.execute(
                        _UPDATE_DOCUMENT_SQL,
                        (
                            *_metadata_values(version.metadata),
                            version.version,
                            version.version_id,
                            _as_utc(version.created_at),
                            version.document_id,
                        ),
                    )
        except UniqueViolation as exc:
            raise DuplicateDocumentVersionError(
                f"version {version.version} already exists for document {version.document_id}"
            ) from exc
        except ForeignKeyViolation as exc:
            raise DocumentRepositoryError(
                f"cannot create version for unknown document {version.document_id}"
            ) from exc
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to create document version") from exc

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        try:
            async with self._database.connection() as conn:
                cursor = await conn.execute(_SELECT_VERSION_SQL, (version_id,))
                row = await cursor.fetchone()
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to read document version") from exc
        return None if row is None else _version_from_row(row)

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        try:
            async with self._database.connection() as conn:
                cursor = await conn.execute(_SELECT_LATEST_VERSION_SQL, (document_id,))
                row = await cursor.fetchone()
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to read latest document version") from exc
        return None if row is None else _version_from_row(row)

    async def update_version_status(
        self,
        version_id: str,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> None:
        failure_code = failure.code if failure is not None else None
        failure_message = failure.message if failure is not None else None
        try:
            async with self._database.connection() as conn, conn.transaction():
                cursor = await conn.execute(
                    _UPDATE_VERSION_STATUS_SQL,
                    (
                        status.value,
                        _as_optional_utc(indexed_at),
                        failure_code,
                        failure_message,
                        version_id,
                    ),
                )
                if cursor.rowcount == 0:
                    raise DocumentRepositoryError(f"unknown version {version_id}")
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to update document version status") from exc

    async def delete_document(self, document_id: str) -> None:
        try:
            async with self._database.connection() as conn, conn.transaction():
                await conn.execute(
                    "DELETE FROM documents WHERE document_id = %s",
                    (document_id,),
                )
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to delete document") from exc

    async def delete_version(self, version_id: str) -> None:
        try:
            async with self._database.connection() as conn, conn.transaction():
                version_cursor = await conn.execute(
                    "SELECT document_id FROM document_versions WHERE version_id = %s",
                    (version_id,),
                )
                version_row = await version_cursor.fetchone()
                if version_row is None:
                    return
                document_id = version_row["document_id"]
                document_cursor = await conn.execute(
                    "SELECT latest_version_id FROM documents WHERE document_id = %s FOR UPDATE",
                    (document_id,),
                )
                document_row = await document_cursor.fetchone()
                await conn.execute(
                    "DELETE FROM document_versions WHERE version_id = %s",
                    (version_id,),
                )
                if document_row is not None and document_row["latest_version_id"] == version_id:
                    latest_cursor = await conn.execute(
                        _SELECT_LATEST_VERSION_BY_DOCUMENT_SQL,
                        (document_id,),
                    )
                    latest_row = await latest_cursor.fetchone()
                    if latest_row is None:
                        await conn.execute(
                            "DELETE FROM documents WHERE document_id = %s",
                            (document_id,),
                        )
                    else:
                        latest = _version_from_row(latest_row)
                        await conn.execute(
                            _UPDATE_DOCUMENT_SQL,
                            (
                                *_metadata_values(latest.metadata),
                                latest.version,
                                latest.version_id,
                                _as_utc(latest.created_at),
                                document_id,
                            ),
                        )
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to delete document version") from exc


class PostgresDocumentChunkRepository:
    def __init__(self, database: PostgresDatabase | str) -> None:
        self._database = (
            database if isinstance(database, PostgresDatabase) else PostgresDatabase(database)
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(PostgresDatabase.from_settings(settings))

    async def replace_chunks(
        self,
        version_id: str,
        chunks: Sequence[DocumentChunk],
    ) -> None:
        chunk_list = list(chunks)
        for chunk in chunk_list:
            if chunk.version_id != version_id:
                raise DocumentRepositoryError("chunk does not belong to the target version")
        try:
            async with self._database.connection() as conn, conn.transaction():
                version_cursor = await conn.execute(
                    "SELECT document_id, version FROM document_versions "
                    "WHERE version_id = %s FOR UPDATE",
                    (version_id,),
                )
                version_row = await version_cursor.fetchone()
                if version_row is None:
                    raise DocumentRepositoryError(f"unknown version {version_id}")
                for chunk in chunk_list:
                    if (
                        chunk.document_id != version_row["document_id"]
                        or chunk.version != version_row["version"]
                    ):
                        raise DocumentRepositoryError(
                            "chunk provenance does not match the target version"
                        )
                await conn.execute(
                    "DELETE FROM document_chunks WHERE version_id = %s",
                    (version_id,),
                )
                if chunk_list:
                    cursor = conn.cursor()
                    try:
                        await cursor.executemany(
                            _INSERT_CHUNK_SQL,
                            [_chunk_values(chunk) for chunk in chunk_list],
                        )
                    finally:
                        await cursor.close()
        except UniqueViolation as exc:
            raise DocumentRepositoryError("chunk identifier conflict") from exc
        except ForeignKeyViolation as exc:
            raise DocumentRepositoryError("chunk references an unknown version") from exc
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to persist document chunks") from exc

    async def get_chunk(self, chunk_id: str) -> DocumentChunk | None:
        try:
            async with self._database.connection() as conn:
                cursor = await conn.execute(_SELECT_CHUNK_SQL, (chunk_id,))
                row = await cursor.fetchone()
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to read document chunk") from exc
        return None if row is None else _chunk_from_row(row)

    async def list_chunks(self, version_id: str) -> list[DocumentChunk]:
        try:
            async with self._database.connection() as conn:
                cursor = await conn.execute(_SELECT_CHUNKS_BY_VERSION_SQL, (version_id,))
                rows = await cursor.fetchall()
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to list document chunks") from exc
        return [_chunk_from_row(row) for row in rows]

    async def delete_chunks(self, version_id: str) -> None:
        try:
            async with self._database.connection() as conn, conn.transaction():
                await conn.execute(
                    "DELETE FROM document_chunks WHERE version_id = %s",
                    (version_id,),
                )
        except psycopg.Error as exc:
            raise DocumentRepositoryError("failed to delete document chunks") from exc


def create_document_repository(settings: Settings) -> PostgresDocumentRepository:
    return PostgresDocumentRepository.from_settings(settings)


def create_chunk_repository(settings: Settings) -> PostgresDocumentChunkRepository:
    return PostgresDocumentChunkRepository.from_settings(settings)
