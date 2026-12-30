import asyncio
from datetime import UTC, date, datetime

import pytest

from aksara.domain.enums import Classification, DocumentStatus
from aksara.retrieval.authorization import AuthorizationPolicy
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.orchestrator import RetrievalOrchestrator
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)
from tests.support.errors import DocumentRepositoryError

FIXED_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _config(
    *,
    business_timezone: str = "UTC",
    embedding_dimensions: int = 8,
    retrieval_result_limit: int = 5,
) -> RetrievalConfig:
    return RetrievalConfig(
        business_timezone=business_timezone,
        embedding_dimensions=embedding_dimensions,
        retrieval_result_limit=retrieval_result_limit,
    )


def _clock() -> datetime:
    return FIXED_NOW


def test_orchestrator_normalizes_query_and_uses_configured_limit() -> None:
    result = make_search_result(chunk=make_chunk(chunk_id="chunk-a"), score=0.9, rank=1)
    provider = MockSearchProvider([result])
    orchestrator = RetrievalOrchestrator(
        search_provider=provider,
        config=_config(retrieval_result_limit=3),
        clock=_clock,
    )

    results = asyncio.run(
        orchestrator.search(
            "  ลาป่วย   ต้องแจ้งใคร  ",
            make_user_context(roles=("employee",), department="operations"),
        )
    )

    assert [item.chunk.chunk_id for item in results] == ["chunk-a"]
    assert len(provider.queries) == 1
    assert provider.queries[0].query == "ลาป่วย ต้องแจ้งใคร"
    assert provider.queries[0].limit == 3


def test_orchestrator_rejects_blank_queries_before_search() -> None:
    provider = MockSearchProvider()
    orchestrator = RetrievalOrchestrator(search_provider=provider, config=_config(), clock=_clock)

    with pytest.raises(ValueError):
        asyncio.run(orchestrator.search("   ", make_user_context()))
    with pytest.raises(ValueError):
        asyncio.run(orchestrator.search("a" * 2001, make_user_context()))
    assert provider.queries == []


def test_orchestrator_does_not_query_for_callers_without_query_role() -> None:
    provider = MockSearchProvider()
    orchestrator = RetrievalOrchestrator(search_provider=provider, config=_config(), clock=_clock)

    results = asyncio.run(
        orchestrator.search(
            "policy",
            make_user_context(roles=("platform_operator",), department="operations"),
        )
    )

    assert results == []
    assert provider.queries == []


def test_orchestrator_drops_unauthorized_expired_and_out_of_scope_results() -> None:
    allowed_chunk = make_chunk(chunk_id="chunk-allowed", version_id="ver-allowed")
    confidential_chunk = make_chunk(chunk_id="chunk-conf", version_id="ver-conf")
    expired_chunk = make_chunk(chunk_id="chunk-expired", version_id="ver-expired")
    provider = MockSearchProvider(
        [
            make_search_result(chunk=allowed_chunk, score=0.9, rank=1),
            make_search_result(
                chunk=confidential_chunk,
                metadata=make_metadata(
                    classification=Classification.CONFIDENTIAL,
                    department="finance",
                ),
                score=0.8,
                rank=2,
            ),
            make_search_result(
                chunk=expired_chunk,
                metadata=make_metadata(
                    effective_from=date(2025, 1, 1),
                    effective_to=date(2025, 12, 31),
                ),
                score=0.7,
                rank=3,
            ),
        ]
    )
    orchestrator = RetrievalOrchestrator(search_provider=provider, config=_config(), clock=_clock)

    results = asyncio.run(
        orchestrator.search(
            "policy",
            make_user_context(roles=("employee",), department="operations"),
        )
    )

    assert [item.chunk.chunk_id for item in results] == ["chunk-allowed"]


def test_orchestrator_rechecks_current_repository_metadata_and_status() -> None:
    repository = MockDocumentRepository()
    active_metadata = make_metadata(
        classification=Classification.CONFIDENTIAL,
        department="operations",
    )
    active_version = make_document_version(
        version_id="ver-active",
        document_id="doc-active",
        status=DocumentStatus.ACTIVE,
        metadata=active_metadata,
    )
    asyncio.run(
        repository.create_document(
            make_document_for_version(active_version),
            active_version,
        )
    )
    superseded_version = make_document_version(
        version_id="ver-superseded",
        document_id="doc-superseded",
        status=DocumentStatus.SUPERSEDED,
    )
    asyncio.run(
        repository.create_document(
            make_document_for_version(superseded_version),
            superseded_version,
        )
    )
    active_result = make_search_result(
        chunk=make_chunk(
            chunk_id="chunk-active",
            document_id="doc-active",
            version_id="ver-active",
            version=1,
        ),
        metadata=active_metadata.model_copy(update={"classification": Classification.INTERNAL}),
        score=0.9,
        rank=1,
    )
    superseded_result = make_search_result(
        chunk=make_chunk(
            chunk_id="chunk-superseded",
            document_id="doc-superseded",
            version_id="ver-superseded",
            version=1,
        ),
        score=0.95,
        rank=2,
    )
    missing_version_result = make_search_result(
        chunk=make_chunk(chunk_id="chunk-missing", version_id="ver-missing"),
        score=0.99,
        rank=3,
    )
    provider = MockSearchProvider([active_result, superseded_result, missing_version_result])
    orchestrator = RetrievalOrchestrator(
        search_provider=provider,
        repository=repository,
        config=_config(),
        clock=_clock,
    )

    results = asyncio.run(
        orchestrator.search(
            "policy",
            make_user_context(
                roles=("employee",),
                department="operations",
                principal_id="user-synthetic-001",
            ),
        )
    )

    assert [item.chunk.chunk_id for item in results] == ["chunk-active"]
    assert results[0].document_metadata.classification is Classification.CONFIDENTIAL
    assert results[0].rank == 1


def test_orchestrator_uses_repository_metadata_for_authorization_denial() -> None:
    repository = MockDocumentRepository()
    restricted_metadata = make_metadata(
        classification=Classification.RESTRICTED,
        department="operations",
    )
    version = make_document_version(
        version_id="ver-restricted",
        document_id="doc-restricted",
        status=DocumentStatus.ACTIVE,
        metadata=restricted_metadata,
    )
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    result = make_search_result(
        chunk=make_chunk(
            chunk_id="chunk-restricted",
            document_id="doc-restricted",
            version_id="ver-restricted",
            version=1,
        ),
        metadata=make_metadata(classification=Classification.INTERNAL),
        score=0.9,
        rank=1,
    )
    provider = MockSearchProvider([result])
    orchestrator = RetrievalOrchestrator(
        search_provider=provider,
        repository=repository,
        config=_config(),
        clock=_clock,
    )

    results = asyncio.run(
        orchestrator.search(
            "policy",
            make_user_context(roles=("employee",), department="operations"),
        )
    )

    assert results == []


def test_orchestrator_propagates_repository_failure_fail_closed() -> None:
    repository = MockDocumentRepository(fail_with=DocumentRepositoryError("repository unavailable"))
    provider = MockSearchProvider([make_search_result(chunk=make_chunk(chunk_id="chunk-a"))])
    orchestrator = RetrievalOrchestrator(
        search_provider=provider,
        repository=repository,
        config=_config(),
        clock=_clock,
    )

    with pytest.raises(DocumentRepositoryError):
        asyncio.run(orchestrator.search("policy", make_user_context()))


def test_orchestrator_renumbers_ranks_after_dropping_results() -> None:
    allowed = make_search_result(
        chunk=make_chunk(chunk_id="chunk-b"),
        metadata=make_metadata(
            classification=Classification.INTERNAL,
            effective_from=date(2026, 1, 1),
        ),
        score=0.8,
        rank=3,
    )
    provider = MockSearchProvider([allowed])
    orchestrator = RetrievalOrchestrator(
        search_provider=provider,
        config=_config(),
        policy=AuthorizationPolicy(),
        clock=_clock,
    )

    results = asyncio.run(orchestrator.search("policy", make_user_context()))

    assert [result.rank for result in results] == [1]
