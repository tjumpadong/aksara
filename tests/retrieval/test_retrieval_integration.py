"""Integration test across the Azure adapter, orchestrator, and repository boundary."""

import asyncio
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient

from aksara.config import Settings
from aksara.domain.enums import Classification, DocumentLanguage, DocumentStatus
from aksara.providers.azure_search import (
    AzureSearchProvider,
    IndexIdentity,
    build_index_schema,
)
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.normalization import ThaiLexicalProcessor
from aksara.retrieval.orchestrator import RetrievalOrchestrator
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.repository import MockDocumentRepository
from tests.providers.fake_azure import FakeIndexClient, FakeSearchClient, FakeSearchHit
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_indexed_chunk,
    make_metadata,
    make_user_context,
)

FIXED_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
TOKENIZER = ThaiLexicalProcessor(engine="newmm")


def test_index_search_and_orchestration_preserve_authorized_source_metadata() -> None:
    config = RetrievalConfig(
        business_timezone="UTC",
        embedding_dimensions=8,
        search_candidate_limit=5,
        search_rerank_min_score=2.0,
        retrieval_result_limit=5,
    )
    identity = IndexIdentity(
        embedding_model_id="fake-embedding-v1",
        embedding_dimensions=8,
        tokenizer_config_version=TOKENIZER.tokenizer_config_version,
    )
    index = build_index_schema(config=config, identity=identity)
    fake_search = FakeSearchClient()
    fake_index = FakeIndexClient(index=index)
    embedding = MockEmbeddingProvider(dimension=8)
    provider = AzureSearchProvider(
        embedding_provider=embedding,
        search_client=cast(SearchClient, fake_search),
        index_client=cast(SearchIndexClient, fake_index),
        config=config,
        clock=lambda: FIXED_NOW,
    )

    metadata = make_metadata(
        title="ขั้นตอนการตรวจสอบอุปกรณ์ / Equipment Inspection Procedure",
        owner="operations-procedure-owner",
        department="operations",
        classification=Classification.CONFIDENTIAL,
        language=DocumentLanguage.THAI,
        source_reference="https://example.invalid/procedures/inspection",
    )
    chunk = make_chunk(
        chunk_id="chunk-integration-001",
        document_id="doc-integration-001",
        version_id="ver-integration-001",
        version=1,
        text="ตรวจสอบแรงดันและบันทึกผลในแบบฟอร์ม",
        language=DocumentLanguage.THAI,
        page=2,
        start_offset=0,
        end_offset=34,
        token_count=10,
    )
    repository = MockDocumentRepository()
    version = make_document_version(
        version_id=chunk.version_id,
        document_id=chunk.document_id,
        version=chunk.version,
        status=DocumentStatus.ACTIVE,
        metadata=metadata,
    )
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    asyncio.run(
        provider.index_chunks(
            [make_indexed_chunk(chunk, metadata, [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8])]
        )
    )

    def handler(_kwargs: dict[str, Any]) -> list[FakeSearchHit]:
        indexed_document = fake_search.uploaded_documents[chunk.chunk_id]
        return [FakeSearchHit(indexed_document, score=0.4, reranker_score=3.6)]

    fake_search.set_search_handler(handler)
    orchestrator = RetrievalOrchestrator(
        search_provider=provider,
        repository=repository,
        config=config,
        clock=lambda: FIXED_NOW,
    )

    results = asyncio.run(
        orchestrator.search(
            "pressure inspection procedure",
            make_user_context(
                principal_id="user-synthetic-001",
                roles=("employee",),
                department="operations",
            ),
        )
    )

    assert [result.chunk.chunk_id for result in results] == ["chunk-integration-001"]
    assert [result.rank for result in results] == [1]
    assert results[0].score == 3.6
    assert results[0].chunk.text == "ตรวจสอบแรงดันและบันทึกผลในแบบฟอร์ม"
    assert results[0].chunk.section_path == chunk.section_path
    assert results[0].chunk.page == 2
    assert results[0].document_metadata.source_reference == (
        "https://example.invalid/procedures/inspection"
    )
    assert results[0].document_metadata.classification is Classification.CONFIDENTIAL
    assert results[0].document_metadata.department == "operations"
    assert embedding.requests == [("pressure inspection procedure",)]
    call = fake_search.search_calls[0]
    assert "vector_queries" in call
    assert "classification eq 'Confidential'" in str(call["filter"])
    assert "effective_from le 2026-06-01T00:00:00Z" in str(call["filter"])


def test_azure_provider_from_settings_requires_search_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AZURE_SEARCH_ENDPOINT", raising=False)
    settings = Settings(_env_file=None)
    try:
        AzureSearchProvider.from_settings(
            settings=settings,
            embedding_provider=MockEmbeddingProvider(dimension=8),
        )
    except ValueError as exc:
        assert "AZURE_SEARCH_ENDPOINT" in str(exc)
    else:
        raise AssertionError("from_settings must fail when AZURE_SEARCH_ENDPOINT is unset")
