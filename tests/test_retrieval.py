import asyncio
import json
from datetime import UTC, datetime

import pytest

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import DocumentChunk, VersionFailure
from aksara.interfaces.embeddings import EmbeddingResult
from aksara.interfaces.llm import FinishReason
from aksara.interfaces.search import SearchQuery
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.protocols import (
    DocumentParser,
    DocumentRepository,
    EmbeddingProvider,
    LLMProvider,
    SearchProvider,
    TextChunker,
)
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.builders import (
    DocumentVersionBuilder,
    make_chunk,
    make_indexed_chunk,
    make_llm_request,
    make_search_result,
    make_user_context,
)
from tests.support.chunker import ReferenceTextChunker
from tests.support.errors import (
    DocumentRepositoryError,
    DuplicateDocumentVersionError,
)
from tests.support.fixtures import load_all_document_fixtures
from tests.support.models import DocumentFixture, EmbeddingFixture, SearchCaseFixture


def test_chunk_and_embedding_fixtures_link_documents_and_versions(
    sample_chunks: tuple[DocumentChunk, ...],
    embedding_fixture: EmbeddingFixture,
) -> None:
    by_version_id = {
        fixture.version.version_id: fixture.version for fixture in load_all_document_fixtures()
    }

    for chunk in sample_chunks:
        version = by_version_id[chunk.version_id]
        assert chunk.document_id == version.document_id
        assert chunk.version == version.version
        assert chunk.section_path
        assert chunk.start_offset < chunk.end_offset

    assert embedding_fixture.chunk_ids == tuple(chunk.chunk_id for chunk in sample_chunks)
    assert embedding_fixture.embedding_result.model_id == "fake-embedding-v1"
    assert embedding_fixture.embedding_result.dimensions == 4
    assert len(embedding_fixture.embedding_result.vectors) == len(sample_chunks)


def test_mock_embedding_provider_is_deterministic_and_normalized() -> None:
    provider = MockEmbeddingProvider(dimension=6)

    result = asyncio.run(provider.embed(["ข้อความเดียวกัน", "same text", "same text"]))

    assert isinstance(result, EmbeddingResult)
    assert result.model_id == "fake-embedding-v1"
    assert result.dimensions == 6
    assert len(result.vectors) == 3
    assert all(len(vector) == 6 for vector in result.vectors)
    assert result.vectors[1] == result.vectors[2]
    assert result.vectors[0] != result.vectors[1]
    for vector in result.vectors:
        squared_norm = sum(value * value for value in vector)
        assert squared_norm == pytest.approx(1.0, abs=1e-4)
    assert provider.requests == [("ข้อความเดียวกัน", "same text", "same text")]

    empty_result = asyncio.run(provider.embed([]))
    assert empty_result.vectors == []
    assert empty_result.dimensions == 6
    assert empty_result.model_id == "fake-embedding-v1"


def test_mock_embedding_provider_rejects_invalid_dimension() -> None:
    with pytest.raises(ValueError, match="dimension"):
        MockEmbeddingProvider(dimension=0)

    with pytest.raises(ValueError, match="dimension"):
        MockEmbeddingProvider(dimension=65)


def test_mock_repository_creates_versions_and_tracks_latest(
    superseded_document: DocumentFixture,
    updated_document: DocumentFixture,
) -> None:
    repository = MockDocumentRepository()
    document_id = superseded_document.version.document_id

    asyncio.run(
        repository.create_document(
            superseded_document.document,
            superseded_document.version,
        )
    )
    assert asyncio.run(repository.get_document(document_id)) == superseded_document.document
    assert (
        asyncio.run(repository.get_version(superseded_document.version.version_id))
        == superseded_document.version
    )
    assert asyncio.run(repository.get_latest_version(document_id)) == superseded_document.version

    asyncio.run(repository.create_version(updated_document.version))

    document = asyncio.run(repository.get_document(document_id))
    assert document is not None
    assert document.latest_version == 2
    assert document.latest_version_id == updated_document.version.version_id
    assert document.metadata == updated_document.version.metadata
    assert document.updated_at == updated_document.version.created_at
    assert asyncio.run(repository.get_latest_version(document_id)) == updated_document.version
    assert (
        asyncio.run(repository.get_version(superseded_document.version.version_id))
        == superseded_document.version
    )
    assert asyncio.run(repository.get_document("doc-missing")) is None
    assert asyncio.run(repository.get_version("ver-missing")) is None
    assert asyncio.run(repository.get_latest_version("doc-missing")) is None


def test_mock_repository_rejects_duplicate_documents_and_versions(
    superseded_document: DocumentFixture,
    updated_document: DocumentFixture,
) -> None:
    repository = MockDocumentRepository()
    asyncio.run(
        repository.create_document(
            superseded_document.document,
            superseded_document.version,
        )
    )

    with pytest.raises(DuplicateDocumentVersionError) as error:
        asyncio.run(
            repository.create_document(
                superseded_document.document,
                superseded_document.version,
            )
        )
    assert error.value.code == "duplicate_document_version"

    with pytest.raises(DuplicateDocumentVersionError):
        asyncio.run(repository.create_version(superseded_document.version))

    duplicate_number = DocumentVersionBuilder(updated_document.version).with_version(1).build()
    with pytest.raises(DuplicateDocumentVersionError):
        asyncio.run(repository.create_version(duplicate_number))

    unknown_document_version = (
        DocumentVersionBuilder(updated_document.version)
        .with_document("doc-missing-001", version_id="ver-missing-001")
        .build()
    )
    with pytest.raises(DocumentRepositoryError) as repository_error:
        asyncio.run(repository.create_version(unknown_document_version))
    assert repository_error.value.code == "repository_unavailable"


def test_mock_repository_updates_version_status_without_changing_content(
    empty_document: DocumentFixture,
) -> None:
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(empty_document.document, empty_document.version))
    failure = VersionFailure(
        code="empty_document",
        message="No usable text was extracted.",
    )

    asyncio.run(
        repository.update_version_status(
            empty_document.version.version_id,
            DocumentStatus.FAILED,
            indexed_at=None,
            failure=failure,
        )
    )
    failed = asyncio.run(repository.get_version(empty_document.version.version_id))

    assert failed is not None
    assert failed.status is DocumentStatus.FAILED
    assert failed.failure == failure
    assert failed.indexed_at is None
    assert failed.content_hash == empty_document.version.content_hash
    assert failed.metadata == empty_document.version.metadata
    assert failed.size_bytes == empty_document.version.size_bytes

    indexed_at = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    asyncio.run(
        repository.update_version_status(
            empty_document.version.version_id,
            DocumentStatus.ACTIVE,
            indexed_at=indexed_at,
            failure=None,
        )
    )
    active = asyncio.run(repository.get_version(empty_document.version.version_id))

    assert active is not None
    assert active.status is DocumentStatus.ACTIVE
    assert active.indexed_at == indexed_at
    assert active.failure is None

    with pytest.raises(DocumentRepositoryError):
        asyncio.run(
            repository.update_version_status(
                "ver-missing",
                DocumentStatus.FAILED,
            )
        )


def test_mock_search_provider_sorts_truncates_and_ranks_deterministically(
    ranked_search_case: SearchCaseFixture,
) -> None:
    provider = MockSearchProvider(list(reversed(ranked_search_case.results)))

    results = asyncio.run(provider.search(ranked_search_case.query))

    assert [result.chunk.chunk_id for result in results] == [
        "chunk-th-policy-001",
        "chunk-mixed-procedure-001",
        "chunk-tables-001",
    ]
    assert [result.rank for result in results] == [1, 2, 3]
    assert provider.queries == [ranked_search_case.query]

    limited_query = ranked_search_case.query.model_copy(update={"limit": 2})
    limited = asyncio.run(provider.search(limited_query))
    assert [result.chunk.chunk_id for result in limited] == [
        "chunk-th-policy-001",
        "chunk-mixed-procedure-001",
    ]
    assert [result.rank for result in limited] == [1, 2]


def test_mock_search_provider_breaks_score_ties_by_chunk_id(
    ranked_search_case: SearchCaseFixture,
) -> None:
    metadata = ranked_search_case.results[0].document_metadata
    first = make_search_result(
        chunk=make_chunk(chunk_id="chunk-b", text="text b"),
        metadata=metadata,
        score=0.5,
        rank=1,
    )
    second = make_search_result(
        chunk=make_chunk(chunk_id="chunk-a", text="text a"),
        metadata=metadata,
        score=0.5,
        rank=2,
    )
    provider = MockSearchProvider([first, second])
    query = SearchQuery(
        query="tie",
        user_context=make_user_context(),
        limit=5,
    )

    results = asyncio.run(provider.search(query))

    assert [result.chunk.chunk_id for result in results] == ["chunk-a", "chunk-b"]
    assert [result.rank for result in results] == [1, 2]


def test_mock_search_provider_applies_configured_authorization_filter(
    ranked_search_case: SearchCaseFixture,
) -> None:
    provider = MockSearchProvider(
        ranked_search_case.results,
        authorization=lambda result, _user_context: result.chunk.document_id != "doc-tables-001",
    )

    results = asyncio.run(provider.search(ranked_search_case.query))

    assert [result.chunk.document_id for result in results] == [
        "doc-th-policy-001",
        "doc-mixed-procedure-001",
    ]
    assert [result.rank for result in results] == [1, 2]


def test_mock_search_provider_returns_empty_for_missing_evidence(
    missing_evidence_case: SearchCaseFixture,
) -> None:
    provider = MockSearchProvider(missing_evidence_case.results)

    assert asyncio.run(provider.search(missing_evidence_case.query)) == []


def test_mock_search_provider_indexes_chunks_idempotently(
    ranked_search_case: SearchCaseFixture,
) -> None:
    provider = MockSearchProvider()
    result = ranked_search_case.results[0]
    first = make_indexed_chunk(
        result.chunk,
        result.document_metadata,
        [0.5, 0.5, 0.5, 0.5],
    )
    replacement = make_indexed_chunk(
        result.chunk,
        result.document_metadata,
        [0.0, 1.0, 0.0, 0.0],
    )

    asyncio.run(provider.index_chunks([first, first]))
    assert provider.indexed_chunks == (first,)

    asyncio.run(provider.index_chunks([replacement]))
    assert provider.indexed_chunks == (replacement,)
    assert len(provider.indexed_chunks) == 1


def test_mock_llm_provider_is_deterministic_and_returns_usage() -> None:
    provider = MockLLMProvider()
    request = make_llm_request(
        "ลาป่วยต้องแจ้งใคร",
        system_prompt="Answer only from the supplied context.",
    )

    first = asyncio.run(provider.generate(request))
    second = asyncio.run(provider.generate(request))

    assert first == second
    assert first.model_id == "fake-chat-v1"
    assert first.finish_reason is FinishReason.STOP
    assert first.input_tokens > 0
    assert first.output_tokens > 0
    assert provider.requests == [request, request]
    payload = json.loads(first.text)
    assert isinstance(payload, dict)
    assert payload["disposition"] == "answered"
    assert "[C1]" in payload["answer"]
    assert payload["claims"]
    assert payload["abstention_message"] == ""


def test_mock_llm_provider_supports_explicit_and_abstain_modes() -> None:
    request = make_llm_request()
    explicit = MockLLMProvider(response_text="Inspect the valve [C1].")
    response = asyncio.run(explicit.generate(request))
    assert response.text == "Inspect the valve [C1]."
    assert response.finish_reason is FinishReason.STOP

    abstained = asyncio.run(MockLLMProvider(mode=MockLLMMode.ABSTAIN).generate(request))
    abstained_payload = json.loads(abstained.text)
    assert isinstance(abstained_payload, dict)
    assert abstained_payload["disposition"] == "abstained"
    assert abstained_payload["answer"] == ""
    assert abstained_payload["claims"] == []
    assert abstained_payload["abstention_message"]
    assert abstained.finish_reason is FinishReason.STOP

    uncited = asyncio.run(MockLLMProvider(mode=MockLLMMode.UNCITED).generate(request))
    uncited_payload = json.loads(uncited.text)
    assert isinstance(uncited_payload, dict)
    assert uncited_payload["disposition"] == "answered"
    assert uncited_payload["claims"] == []
    assert uncited.text != abstained.text
    assert uncited.finish_reason is FinishReason.STOP


def test_mock_adapters_satisfy_shared_contract_protocols() -> None:
    repository: DocumentRepository = MockDocumentRepository()
    parser: DocumentParser = MockDocumentParser()
    chunker: TextChunker = ReferenceTextChunker()
    embeddings: EmbeddingProvider = MockEmbeddingProvider()
    search: SearchProvider = MockSearchProvider()
    llm: LLMProvider = MockLLMProvider()

    assert all((repository, parser, chunker, embeddings, search, llm))
