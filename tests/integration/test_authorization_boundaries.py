from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aksara.domain.enums import Classification, DocumentLanguage, DocumentStatus
from aksara.domain.models import DocumentMetadata, UserContext
from aksara.interfaces.search import IndexedChunk, SearchQuery
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.api_harness import WorkflowHarness, create_harness_app
from tests.integration.harness import (
    InMemoryLexicalSearchProvider,
    answer_question,
    is_document_authorized,
)
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)
from tests.support.chunker import ReferenceTextChunker

QUERY_TEXT = "What does the quarterly compliance review procedure require?"


@pytest.mark.parametrize(
    ("classification", "document_department", "user_context", "expected"),
    [
        (
            Classification.INTERNAL,
            "operations",
            make_user_context(roles=("employee",), department="operations"),
            True,
        ),
        (
            Classification.INTERNAL,
            "operations",
            make_user_context(roles=(), department="operations"),
            False,
        ),
        (
            Classification.INTERNAL,
            "operations",
            make_user_context(roles=("platform_operator",), department="operations"),
            False,
        ),
        (
            Classification.INTERNAL,
            "operations",
            make_user_context(roles=("evaluator",), department=None),
            True,
        ),
        (
            Classification.CONFIDENTIAL,
            "finance",
            make_user_context(roles=("employee",), department="finance"),
            True,
        ),
        (
            Classification.CONFIDENTIAL,
            "finance",
            make_user_context(roles=("knowledge_admin",), department="finance"),
            True,
        ),
        (
            Classification.CONFIDENTIAL,
            "finance",
            make_user_context(roles=("employee",), department="operations"),
            False,
        ),
        (
            Classification.CONFIDENTIAL,
            "finance",
            make_user_context(roles=("employee",), department=None),
            False,
        ),
        (
            Classification.CONFIDENTIAL,
            "finance",
            make_user_context(roles=(), department="finance"),
            False,
        ),
        (
            Classification.RESTRICTED,
            "human-resources",
            make_user_context(roles=("employee",), department="human-resources"),
            False,
        ),
        (
            Classification.RESTRICTED,
            "human-resources",
            make_user_context(
                roles=("employee", "restricted_reader"),
                department="human-resources",
            ),
            True,
        ),
        (
            Classification.RESTRICTED,
            "human-resources",
            make_user_context(
                roles=("employee",),
                groups=("restricted-readers",),
                department="human-resources",
            ),
            True,
        ),
        (
            Classification.RESTRICTED,
            "human-resources",
            make_user_context(
                roles=("employee", "restricted_reader"),
                department="operations",
            ),
            False,
        ),
        (
            Classification.RESTRICTED,
            "human-resources",
            make_user_context(roles=("platform_operator",), department="human-resources"),
            False,
        ),
    ],
)
def test_authorization_matrix_matches_security_specification(
    classification: Classification,
    document_department: str,
    user_context: UserContext,
    expected: bool,
) -> None:
    metadata = make_metadata(
        department=document_department,
        classification=classification,
    )

    assert is_document_authorized(metadata, user_context) is expected


def test_department_comparison_trims_surrounding_whitespace() -> None:
    metadata = make_metadata(department="operations", classification=Classification.CONFIDENTIAL)
    user = make_user_context(roles=("employee",), department=" operations ")

    assert is_document_authorized(metadata, user) is True


def _index_corpus(search: InMemoryLexicalSearchProvider) -> None:
    documents: list[tuple[str, DocumentMetadata]] = [
        (
            "chk-auth-internal",
            make_metadata(
                title="Internal Operations Notice",
                department="operations",
                classification=Classification.INTERNAL,
            ),
        ),
        (
            "chk-auth-confidential",
            make_metadata(
                title="Confidential Finance Policy",
                department="finance",
                classification=Classification.CONFIDENTIAL,
            ),
        ),
        (
            "chk-auth-restricted",
            make_metadata(
                title="Restricted HR Policy",
                department="human-resources",
                classification=Classification.RESTRICTED,
            ),
        ),
    ]
    indexed: list[IndexedChunk] = []
    for chunk_id, metadata in documents:
        chunk = make_chunk(
            chunk_id=chunk_id,
            document_id=f"doc-{chunk_id}",
            version_id=f"ver-{chunk_id}",
            text=QUERY_TEXT,
            language=DocumentLanguage.ENGLISH,
            page=None,
        )
        indexed.append(
            IndexedChunk(
                chunk=chunk,
                document_metadata=metadata,
                embedding=[0.25, 0.25, 0.25, 0.25],
                embedding_model_id="fake-embedding-v1",
            )
        )
    asyncio.run(search.index_chunks(indexed))


@pytest.mark.parametrize(
    ("user_context", "expected_chunk_ids"),
    [
        (
            make_user_context(roles=("employee",), department="operations"),
            ["chk-auth-internal"],
        ),
        (
            make_user_context(roles=("employee",), department="finance"),
            ["chk-auth-internal", "chk-auth-confidential"],
        ),
        (
            make_user_context(
                roles=("employee", "restricted_reader"),
                department="human-resources",
            ),
            ["chk-auth-internal", "chk-auth-restricted"],
        ),
        (
            make_user_context(roles=("employee",), department=None),
            ["chk-auth-internal"],
        ),
    ],
)
def test_search_applies_authorization_before_returning_or_counting_results(
    user_context: UserContext,
    expected_chunk_ids: list[str],
) -> None:
    search = InMemoryLexicalSearchProvider(min_score=0.1)
    _index_corpus(search)

    results = asyncio.run(
        search.search(
            SearchQuery(
                query=QUERY_TEXT,
                user_context=user_context,
                limit=10,
            )
        )
    )

    observed = {result.chunk.chunk_id for result in results}
    assert observed == set(expected_chunk_ids)
    assert len(results) == len(expected_chunk_ids)


def test_post_retrieval_recheck_blocks_leaked_restricted_search_result() -> None:
    metadata = make_metadata(
        title="Restricted HR Policy",
        department="human-resources",
        classification=Classification.RESTRICTED,
    )
    version = make_document_version(
        document_id="doc-auth-restricted-001",
        version_id="ver-auth-restricted-001",
        metadata=metadata,
        content=b"Restricted disciplinary investigation procedure.",
    )
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id="chk-auth-restricted-001",
        document_id="doc-auth-restricted-001",
        version_id="ver-auth-restricted-001",
        text="Restricted disciplinary investigation procedure.",
        page=None,
    )
    leaked_result = make_search_result(
        chunk=chunk,
        metadata=metadata,
        score=0.99,
        rank=1,
    )
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What is the disciplinary investigation procedure?",
            user,
            repository=repository,
            search=MockSearchProvider([leaked_result]),
            llm=MockLLMProvider(),
        )
    )

    assert outcome.answer.citations == []
    assert outcome.llm_called is False
    assert "Restricted" not in outcome.answer.text
    assert "disciplinary" not in outcome.answer.text.lower()


def test_document_status_hides_restricted_document_from_unauthorized_callers() -> None:
    metadata = make_metadata(
        title="Restricted HR Policy",
        department="human-resources",
        classification=Classification.RESTRICTED,
    )
    version = make_document_version(
        document_id="doc-auth-status-001",
        version_id="ver-auth-status-001",
        metadata=metadata,
        content=b"Restricted content.",
    )
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    tokens = {
        "ops-employee-token": make_user_context(
            roles=("employee",),
            department="operations",
        ),
        "hr-restricted-token": make_user_context(
            roles=("employee", "restricted_reader"),
            department="human-resources",
        ),
    }
    harness = WorkflowHarness(
        repository=repository,
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4),
        search=MockSearchProvider(),
        llm=MockLLMProvider(),
        tokens=tokens,
    )
    app = create_harness_app(harness)

    with TestClient(app) as client:
        unauthorized = client.get(
            "/api/v1/documents/doc-auth-status-001",
            headers={"Authorization": "Bearer ops-employee-token"},
        )
        authorized = client.get(
            "/api/v1/documents/doc-auth-status-001",
            headers={"Authorization": "Bearer hr-restricted-token"},
        )

    assert unauthorized.status_code == 404
    assert unauthorized.json()["error"]["code"] == "not_found"
    assert "Restricted HR Policy" not in unauthorized.text
    assert authorized.status_code == 200
    assert authorized.json()["metadata"]["title"] == "Restricted HR Policy"
    assert authorized.json()["latest_version"]["status"] == DocumentStatus.ACTIVE.value


def test_public_classification_is_rejected_by_metadata_contract() -> None:
    with pytest.raises(ValidationError):
        DocumentMetadata.model_validate(
            {
                "title": "Invalid Classification",
                "owner": "owner",
                "department": "operations",
                "classification": "Public",
                "language": "en",
                "effective_from": "2026-01-01",
                "effective_to": None,
                "source_reference": "synthetic-invalid",
            }
        )
