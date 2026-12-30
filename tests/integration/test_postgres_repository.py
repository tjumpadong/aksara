import asyncio
from collections.abc import Coroutine
from datetime import UTC, date, datetime
from typing import Any

import pytest

from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.errors import (
    DocumentRepositoryError,
    DuplicateDocumentVersionError,
)
from aksara.domain.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    VersionFailure,
)
from aksara.repositories.database import PostgresDatabase
from aksara.repositories.postgres import (
    PostgresDocumentChunkRepository,
    PostgresDocumentRepository,
)
from tests.support.builders import (
    DocumentChunkBuilder,
    DocumentVersionBuilder,
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
)


def run(coro: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coro)


@pytest.fixture
def document_repository(migrated_database: PostgresDatabase) -> PostgresDocumentRepository:
    return PostgresDocumentRepository(migrated_database)


@pytest.fixture
def chunk_repository(migrated_database: PostgresDatabase) -> PostgresDocumentChunkRepository:
    return PostgresDocumentChunkRepository(migrated_database)


@pytest.fixture
def stored_version(document_repository: PostgresDocumentRepository) -> DocumentVersion:
    version = make_document_version(status=DocumentStatus.STORED)
    document = make_document_for_version(version)
    run(document_repository.create_document(document, version))
    return version


def test_create_document_persists_document_and_version(
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    document = run(document_repository.get_document(stored_version.document_id))
    assert isinstance(document, Document)
    assert document.metadata == stored_version.metadata
    assert document.latest_version == 1
    assert document.latest_version_id == stored_version.version_id
    assert document.created_at == stored_version.created_at
    assert document.updated_at == stored_version.created_at

    version = run(document_repository.get_version(stored_version.version_id))
    assert version == stored_version

    latest = run(document_repository.get_latest_version(stored_version.document_id))
    assert latest == stored_version


def test_missing_records_return_none(
    document_repository: PostgresDocumentRepository,
) -> None:
    assert run(document_repository.get_document("doc-missing")) is None
    assert run(document_repository.get_version("ver-missing")) is None
    assert run(document_repository.get_latest_version("doc-missing")) is None


def test_create_document_rejects_mismatched_pointers(
    document_repository: PostgresDocumentRepository,
) -> None:
    version = make_document_version(
        version_id="ver-mismatch-1",
        document_id="doc-mismatch-1",
    )
    document = make_document_for_version(version)
    wrong_document = Document(
        document_id=document.document_id,
        metadata=document.metadata,
        latest_version=2,
        latest_version_id="ver-mismatch-2",
        created_at=document.created_at,
        updated_at=document.updated_at,
    )

    with pytest.raises(DocumentRepositoryError) as error:
        run(document_repository.create_document(wrong_document, version))

    assert error.value.code == "repository_unavailable"
    assert run(document_repository.get_document(document.document_id)) is None


def test_create_document_rejects_duplicates(
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    document = make_document_for_version(stored_version)
    with pytest.raises(DuplicateDocumentVersionError) as error:
        run(document_repository.create_document(document, stored_version))
    assert error.value.code == "duplicate_document_version"


def test_create_version_advances_latest_pointer_and_keeps_previous_version(
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    second = (
        DocumentVersionBuilder(stored_version)
        .with_document(stored_version.document_id, version_id="ver-test-002")
        .with_version(2)
        .with_status(DocumentStatus.STORED, indexed_at=None, failure=None)
        .with_metadata(
            make_metadata(title="Updated Synthetic Test Policy", source_reference="policy-v2")
        )
        .build()
    )
    run(document_repository.create_version(second))

    document = run(document_repository.get_document(stored_version.document_id))
    assert isinstance(document, Document)
    assert document.metadata == second.metadata
    assert document.latest_version == 2
    assert document.latest_version_id == second.version_id
    assert document.updated_at == second.created_at

    assert run(document_repository.get_version(stored_version.version_id)) == stored_version
    assert run(document_repository.get_latest_version(stored_version.document_id)) == second


def test_create_version_rejects_duplicate_version_number(
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    duplicate = (
        DocumentVersionBuilder(stored_version)
        .with_document(stored_version.document_id, version_id="ver-duplicate-2")
        .with_version(1)
        .build()
    )
    with pytest.raises(DuplicateDocumentVersionError):
        run(document_repository.create_version(duplicate))

    document = run(document_repository.get_document(stored_version.document_id))
    assert isinstance(document, Document)
    assert document.latest_version_id == stored_version.version_id


def test_create_version_rejects_unknown_document(
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    orphan = (
        DocumentVersionBuilder(stored_version)
        .with_document("doc-missing", version_id="ver-missing-2")
        .build()
    )
    with pytest.raises(DocumentRepositoryError) as error:
        run(document_repository.create_version(orphan))
    assert error.value.code == "repository_unavailable"


def test_update_version_status_changes_only_lifecycle_fields(
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    indexed_at = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    failure = VersionFailure(code="empty_document", message="No usable text was extracted.")
    run(
        document_repository.update_version_status(
            stored_version.version_id,
            DocumentStatus.FAILED,
            indexed_at=None,
            failure=failure,
        )
    )
    failed = run(document_repository.get_version(stored_version.version_id))
    assert isinstance(failed, DocumentVersion)
    assert failed.status is DocumentStatus.FAILED
    assert failed.failure == failure
    assert failed.indexed_at is None
    assert failed.content_hash == stored_version.content_hash
    assert failed.metadata == stored_version.metadata

    run(
        document_repository.update_version_status(
            stored_version.version_id,
            DocumentStatus.ACTIVE,
            indexed_at=indexed_at,
            failure=None,
        )
    )
    active = run(document_repository.get_version(stored_version.version_id))
    assert isinstance(active, DocumentVersion)
    assert active.status is DocumentStatus.ACTIVE
    assert active.indexed_at == indexed_at
    assert active.failure is None


def test_update_version_status_rejects_unknown_version(
    document_repository: PostgresDocumentRepository,
) -> None:
    with pytest.raises(DocumentRepositoryError):
        run(
            document_repository.update_version_status(
                "ver-missing",
                DocumentStatus.FAILED,
            )
        )


def test_document_deletion_cascades_versions_and_chunks(
    document_repository: PostgresDocumentRepository,
    chunk_repository: PostgresDocumentChunkRepository,
    stored_version: DocumentVersion,
) -> None:
    chunk = make_chunk(document_id=stored_version.document_id, version_id=stored_version.version_id)
    run(chunk_repository.replace_chunks(stored_version.version_id, [chunk]))

    run(document_repository.delete_document(stored_version.document_id))

    assert run(document_repository.get_document(stored_version.document_id)) is None
    assert run(document_repository.get_version(stored_version.version_id)) is None
    assert run(chunk_repository.list_chunks(stored_version.version_id)) == []
    assert run(chunk_repository.get_chunk(chunk.chunk_id)) is None


def test_version_deletion_repoints_latest_or_removes_document(
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    second = (
        DocumentVersionBuilder(stored_version)
        .with_document(stored_version.document_id, version_id="ver-test-002")
        .with_version(2)
        .with_status(DocumentStatus.STORED, indexed_at=None, failure=None)
        .with_metadata(make_metadata(title="Second Synthetic Test Policy"))
        .build()
    )
    run(document_repository.create_version(second))

    run(document_repository.delete_version(second.version_id))

    document = run(document_repository.get_document(stored_version.document_id))
    assert isinstance(document, Document)
    assert document.latest_version == 1
    assert document.latest_version_id == stored_version.version_id

    run(document_repository.delete_version(stored_version.version_id))
    assert run(document_repository.get_document(stored_version.document_id)) is None


def test_chunk_repository_replaces_and_lists_chunks(
    chunk_repository: PostgresDocumentChunkRepository,
    stored_version: DocumentVersion,
) -> None:
    first = make_chunk(
        chunk_id="chunk-order-1",
        document_id=stored_version.document_id,
        version_id=stored_version.version_id,
        ordinal=0,
    )
    second = (
        DocumentChunkBuilder(first)
        .with_document(
            stored_version.document_id,
            version_id=stored_version.version_id,
            version=1,
        )
        .with_text("Second synthetic chunk.")
        .build()
    )
    second = DocumentChunk(
        chunk_id="chunk-order-2",
        document_id=stored_version.document_id,
        version_id=stored_version.version_id,
        version=1,
        ordinal=1,
        text="Second synthetic chunk.",
        language=second.language,
        section_path=second.section_path,
        page=second.page,
        start_offset=30,
        end_offset=53,
        token_count=second.token_count,
        pipeline_version=second.pipeline_version,
    )

    run(chunk_repository.replace_chunks(stored_version.version_id, [second, first]))
    listed = run(chunk_repository.list_chunks(stored_version.version_id))
    assert isinstance(listed, list)
    assert [chunk.chunk_id for chunk in listed] == [first.chunk_id, second.chunk_id]

    again = run(chunk_repository.replace_chunks(stored_version.version_id, [second]))
    assert again is None
    assert (
        run(chunk_repository.list_chunks(stored_version.version_id))[0].chunk_id == second.chunk_id
    )

    fetched = run(chunk_repository.get_chunk(second.chunk_id))
    assert fetched == second
    assert run(chunk_repository.get_chunk("chunk-missing")) is None


def test_chunk_repository_rejects_mismatched_provenance(
    chunk_repository: PostgresDocumentChunkRepository,
    stored_version: DocumentVersion,
) -> None:
    mismatched = make_chunk(
        chunk_id="chunk-mismatch",
        document_id="doc-other",
        version_id="ver-other",
    )
    with pytest.raises(DocumentRepositoryError):
        run(chunk_repository.replace_chunks(stored_version.version_id, [mismatched]))
    assert run(chunk_repository.list_chunks(stored_version.version_id)) == []


def test_chunk_repository_rejects_unknown_version(
    chunk_repository: PostgresDocumentChunkRepository,
) -> None:
    chunk = make_chunk(chunk_id="chunk-orphan", document_id="doc-missing", version_id="ver-missing")
    with pytest.raises(DocumentRepositoryError):
        run(chunk_repository.replace_chunks("ver-missing", [chunk]))


def test_delete_chunks_removes_only_that_version(
    chunk_repository: PostgresDocumentChunkRepository,
    document_repository: PostgresDocumentRepository,
    stored_version: DocumentVersion,
) -> None:
    chunk = make_chunk(document_id=stored_version.document_id, version_id=stored_version.version_id)
    run(chunk_repository.replace_chunks(stored_version.version_id, [chunk]))

    run(chunk_repository.delete_chunks(stored_version.version_id))

    assert run(chunk_repository.list_chunks(stored_version.version_id)) == []
    assert run(document_repository.get_version(stored_version.version_id)) == stored_version


def test_repository_factories_use_configured_database() -> None:
    settings_database = PostgresDatabase("postgresql://aksara:local-secret@localhost:5432/aksara")
    document_repository = PostgresDocumentRepository(settings_database)
    chunk_repository = PostgresDocumentChunkRepository(settings_database)

    assert isinstance(document_repository, PostgresDocumentRepository)
    assert isinstance(chunk_repository, PostgresDocumentChunkRepository)


def test_document_formats_round_trip(
    document_repository: PostgresDocumentRepository,
) -> None:
    version = (
        DocumentVersionBuilder(make_document_version())
        .with_document("doc-format-1", version_id="ver-format-1")
        .with_status(DocumentStatus.STORED, indexed_at=None, failure=None)
        .build()
    )
    version = DocumentVersion(
        version_id=version.version_id,
        document_id=version.document_id,
        version=version.version,
        status=version.status,
        metadata=version.metadata,
        format=DocumentFormat.PDF,
        media_type="application/pdf",
        original_filename="synthetic_policy.pdf",
        size_bytes=version.size_bytes,
        content_hash=version.content_hash,
        created_at=version.created_at,
        indexed_at=version.indexed_at,
        failure=version.failure,
    )
    document = make_document_for_version(version)
    run(document_repository.create_document(document, version))

    persisted = run(document_repository.get_version(version.version_id))
    assert isinstance(persisted, DocumentVersion)
    assert persisted.format is DocumentFormat.PDF
    assert persisted.media_type == "application/pdf"
    assert persisted.metadata.effective_from == date(2026, 1, 1)
