from __future__ import annotations

import asyncio
from datetime import date

from aksara.domain.enums import DocumentLanguage, DocumentStatus
from aksara.interfaces.search import SearchQuery
from tests.integration.factories import (
    DEFAULT_DOCUMENT_BYTES,
    ingest_document,
    make_components,
    make_stored_document,
)
from tests.integration.harness import process_version
from tests.support.builders import make_document_version, make_metadata, make_user_context


def test_ingestion_indexes_chunks_and_makes_document_retrievable() -> None:
    components = make_components()
    document, version = make_stored_document()

    outcome = asyncio.run(ingest_document(components, document, version, DEFAULT_DOCUMENT_BYTES))

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.failure is None
    assert outcome.chunk_ids
    stored_version = asyncio.run(components.repository.get_version(version.version_id))
    assert stored_version is not None
    assert stored_version.status is DocumentStatus.ACTIVE
    assert stored_version.indexed_at is not None
    indexed = components.search.indexed_chunks
    assert {item.chunk.chunk_id for item in indexed} == set(outcome.chunk_ids)
    assert all(item.chunk.document_id == document.document_id for item in indexed)
    assert all(item.chunk.version_id == version.version_id for item in indexed)
    assert all(item.embedding_model_id == "fake-embedding-v1" for item in indexed)
    assert all(item.embedding for item in indexed)
    assert components.embeddings.requests

    employee = make_user_context(roles=("employee",), department="operations")
    results = asyncio.run(
        components.search.search(
            SearchQuery(
                query="What must be inspected before restarting the fuel line?",
                user_context=employee,
                limit=5,
            )
        )
    )

    assert results
    assert results[0].chunk.document_id == document.document_id
    assert results[0].rank == 1
    assert "valve body" in results[0].chunk.text


def test_thai_document_chunking_and_retrieval_preserve_thai_evidence() -> None:
    content = (
        "# นโยบายการลา (เอกสารสังเคราะห์)\n\n## 1. การลาป่วย\nพนักงานต้องแจ้งหัวหน้างานทันทีภายในวันที่เริ่มลา\n"
    ).encode()
    metadata = make_metadata(
        title="นโยบายการลา (เอกสารสังเคราะห์)",
        owner="human-resources-policy-owner",
        department="human-resources",
        language=DocumentLanguage.THAI,
        source_reference="synthetic-int-th-leave",
    )
    components = make_components()
    document, version = make_stored_document(
        metadata=metadata,
        content=content,
        document_id="doc-int-th-001",
        version_id="ver-int-th-001",
        original_filename="synthetic-th.txt",
    )

    outcome = asyncio.run(ingest_document(components, document, version, content))

    assert outcome.status is DocumentStatus.ACTIVE
    indexed = components.search.indexed_chunks
    assert any(item.chunk.language is DocumentLanguage.THAI for item in indexed)
    assert any("ลาป่วย" in item.chunk.text for item in indexed)

    user = make_user_context(roles=("employee",), department="human-resources")
    results = asyncio.run(
        components.search.search(
            SearchQuery(
                query="ลาป่วยต้องแจ้งหัวหน้างานเมื่อไร?",
                user_context=user,
                limit=5,
            )
        )
    )

    assert results
    assert results[0].chunk.document_id == document.document_id
    assert "หัวหน้างาน" in results[0].chunk.text


def test_superseded_version_is_excluded_after_current_version_is_ingested() -> None:
    today = date(2026, 12, 16)
    components = make_components(today=today)
    old_metadata = make_metadata(
        title="Operations Notice (2025 Edition)",
        department="operations",
        language=DocumentLanguage.ENGLISH,
        effective_from=date(2025, 1, 2),
        effective_to=date(2025, 12, 31),
        source_reference="synthetic-int-ops-v1",
    )
    old_content = b"# Operations Notice\nThe operations office opens at 08:00 on weekdays.\n"
    document, v1 = make_stored_document(
        metadata=old_metadata,
        content=old_content,
        document_id="doc-int-versioned-001",
        version_id="ver-int-versioned-001",
    )
    asyncio.run(
        ingest_document(
            components,
            document,
            v1,
            old_content,
            today=date(2025, 6, 1),
        )
    )

    new_metadata = make_metadata(
        title="Operations Notice (2026 Edition)",
        department="operations",
        language=DocumentLanguage.ENGLISH,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        source_reference="synthetic-int-ops-v2",
    )
    new_content = (
        b"# Operations Notice\nThe operations office now opens at 07:30 and closes at 17:30 "
        b"on weekdays.\n"
    )
    v2 = make_document_version(
        version_id="ver-int-versioned-002",
        document_id="doc-int-versioned-001",
        version=2,
        status=DocumentStatus.STORED,
        metadata=new_metadata,
        original_filename="synthetic-v2.txt",
        content=new_content,
        indexed_at=None,
    )
    asyncio.run(components.repository.create_version(v2))

    outcome_v2 = asyncio.run(
        process_version(
            repository=components.repository,
            version_id=v2.version_id,
            content=new_content,
            parser=components.parser,
            chunker=components.chunker,
            embeddings=components.embeddings,
            search=components.search,
            today=today,
        )
    )
    asyncio.run(
        components.repository.update_version_status(v1.version_id, DocumentStatus.SUPERSEDED)
    )

    assert outcome_v2.status is DocumentStatus.ACTIVE
    user = make_user_context(roles=("employee",), department="operations")
    results = asyncio.run(
        components.search.search(
            SearchQuery(
                query="What time does the operations office open?",
                user_context=user,
                limit=10,
            )
        )
    )

    assert results
    assert {result.chunk.version_id for result in results} == {v2.version_id}
    assert all(result.chunk.version == 2 for result in results)
