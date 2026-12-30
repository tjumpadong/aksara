from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aksara.domain.enums import DocumentStatus
from aksara.domain.errors import (
    DocumentParsingError,
    DocumentRepositoryError,
    EmbeddingProviderError,
    LLMProviderError,
    SearchProviderError,
)
from aksara.domain.models import SearchResult, UserContext
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.api_harness import WorkflowHarness, create_harness_app
from tests.integration.factories import (
    DEFAULT_DOCUMENT_BYTES,
    ingest_document,
    make_components,
    make_stored_document,
)
from tests.integration.harness import InMemoryLexicalSearchProvider, answer_question
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)
from tests.support.chunker import ReferenceTextChunker


@pytest.mark.parametrize(
    ("parser", "embeddings", "search", "expected_code"),
    [
        (
            MockDocumentParser(fail_with=DocumentParsingError("parser unavailable")),
            None,
            None,
            "parser_error",
        ),
        (
            None,
            MockEmbeddingProvider(
                dimension=4,
                fail_with=EmbeddingProviderError("embedding unavailable"),
            ),
            None,
            "embedding_provider_unavailable",
        ),
        (
            None,
            None,
            InMemoryLexicalSearchProvider(fail_with=SearchProviderError("search unavailable")),
            "search_provider_unavailable",
        ),
    ],
)
def test_ingestion_provider_failure_leaves_version_retry_pending_without_indexing(
    parser: MockDocumentParser | None,
    embeddings: MockEmbeddingProvider | None,
    search: InMemoryLexicalSearchProvider | None,
    expected_code: str,
) -> None:
    components = make_components(parser=parser, embeddings=embeddings, search=search)
    document, version = make_stored_document()

    outcome = asyncio.run(ingest_document(components, document, version, DEFAULT_DOCUMENT_BYTES))

    assert outcome.status is DocumentStatus.RETRY_PENDING
    assert outcome.failure is not None
    assert outcome.failure.code == expected_code
    assert outcome.chunk_ids == ()
    assert components.search.indexed_chunks == ()
    stored = asyncio.run(components.repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.RETRY_PENDING
    assert stored.failure == outcome.failure


def test_ingestion_repository_failure_propagates_visibly() -> None:
    components = make_components()
    components.repository = MockDocumentRepository(
        fail_with=DocumentRepositoryError("repository unavailable")
    )
    document, version = make_stored_document()

    with pytest.raises(DocumentRepositoryError):
        asyncio.run(ingest_document(components, document, version, DEFAULT_DOCUMENT_BYTES))


def _active_answer_fixtures() -> tuple[MockDocumentRepository, SearchResult]:
    metadata = make_metadata()
    version = make_document_version(
        document_id="doc-int-provider-001",
        version_id="ver-int-provider-001",
        metadata=metadata,
        content=b"Before restarting the fuel line, inspect the valve body and inlet seal.",
    )
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id="chk-doc-int-provider-001",
        document_id="doc-int-provider-001",
        version_id="ver-int-provider-001",
        text="Before restarting the fuel line, inspect the valve body and inlet seal.",
        page=None,
    )
    result = make_search_result(chunk=chunk, metadata=metadata, score=0.9, rank=1)
    return repository, result


def test_query_search_provider_failure_propagates_typed_error() -> None:
    repository, result = _active_answer_fixtures()
    user = make_user_context(roles=("employee",), department="operations")
    search = MockSearchProvider([result], fail_with=SearchProviderError("search down"))

    with pytest.raises(SearchProviderError):
        asyncio.run(
            answer_question(
                "What must be inspected?",
                user,
                repository=repository,
                search=search,
                llm=MockLLMProvider(),
                today=date(2026, 12, 16),
            )
        )


def test_query_llm_provider_failure_propagates_typed_error() -> None:
    repository, result = _active_answer_fixtures()
    user = make_user_context(roles=("employee",), department="operations")
    llm = MockLLMProvider(fail_with=LLMProviderError("llm down"))

    with pytest.raises(LLMProviderError):
        asyncio.run(
            answer_question(
                "What must be inspected?",
                user,
                repository=repository,
                search=MockSearchProvider([result]),
                llm=llm,
                today=date(2026, 12, 16),
            )
        )


def test_query_repository_failure_fails_closed() -> None:
    _, result = _active_answer_fixtures()
    user = make_user_context(roles=("employee",), department="operations")
    repository = MockDocumentRepository(fail_with=DocumentRepositoryError("repository down"))

    with pytest.raises(DocumentRepositoryError):
        asyncio.run(
            answer_question(
                "What must be inspected?",
                user,
                repository=repository,
                search=MockSearchProvider([result]),
                llm=MockLLMProvider(),
                today=date(2026, 12, 16),
            )
        )


def _question_tokens() -> dict[str, UserContext]:
    return {
        "employee-token": UserContext(
            principal_id="employee-001",
            roles=frozenset({"employee"}),
            groups=frozenset(),
            department="operations",
        )
    }


def _assert_503_envelope(response: Any, request_id: str) -> None:
    assert response.status_code == 503
    assert response.headers["X-Request-ID"] == request_id
    payload = response.json()
    assert payload["error"]["code"] == "dependency_unavailable"
    assert payload["error"]["request_id"] == request_id
    assert payload["error"]["details"] == []


def test_question_api_maps_search_failure_to_503_without_unfiltered_fallback() -> None:
    harness = WorkflowHarness(
        repository=MockDocumentRepository(),
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4),
        search=MockSearchProvider(fail_with=SearchProviderError("search down")),
        llm=MockLLMProvider(),
        tokens=_question_tokens(),
    )
    app = create_harness_app(harness)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected?"},
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "provider-search-fail",
            },
        )

    _assert_503_envelope(response, "provider-search-fail")


def test_question_api_maps_llm_failure_to_503() -> None:
    repository, result = _active_answer_fixtures()
    harness = WorkflowHarness(
        repository=repository,
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4),
        search=MockSearchProvider([result]),
        llm=MockLLMProvider(fail_with=LLMProviderError("llm down")),
        tokens=_question_tokens(),
    )
    app = create_harness_app(harness)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected?"},
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "provider-llm-fail",
            },
        )

    _assert_503_envelope(response, "provider-llm-fail")


def test_question_api_maps_repository_failure_to_503_fail_closed() -> None:
    _, result = _active_answer_fixtures()
    harness = WorkflowHarness(
        repository=MockDocumentRepository(fail_with=DocumentRepositoryError("repository down")),
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4),
        search=MockSearchProvider([result]),
        llm=MockLLMProvider(),
        tokens=_question_tokens(),
    )
    app = create_harness_app(harness)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected?"},
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "provider-repo-fail",
            },
        )

    _assert_503_envelope(response, "provider-repo-fail")
