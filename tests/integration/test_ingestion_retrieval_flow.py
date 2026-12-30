import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast

from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient

from aksara.domain.enums import Classification, DocumentLanguage, DocumentStatus
from aksara.domain.models import DocumentMetadata
from aksara.ingestion.intake import build_stored_document, validate_submission
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionOutcome, IngestionPipeline, IngestionSettings
from aksara.providers.azure_search import AzureSearchProvider
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.orchestrator import RetrievalOrchestrator
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.repository import MockDocumentRepository
from tests.providers.fake_azure import FakeIndexClient, FakeSearchClient, FakeSearchHit
from tests.support.builders import make_metadata, make_user_context

FIXED_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
MODEL = "text-embedding-3-large"
DIMENSIONS = 8


@dataclass
class _Flow:
    provider: AzureSearchProvider
    fake_search: FakeSearchClient
    repository: MockDocumentRepository
    embedding: MockEmbeddingProvider
    config: RetrievalConfig


async def _build_flow() -> _Flow:
    config = RetrievalConfig(
        business_timezone="UTC",
        embedding_dimensions=DIMENSIONS,
        search_candidate_limit=10,
        search_rerank_min_score=2.0,
        retrieval_result_limit=5,
    )
    fake_search = FakeSearchClient()
    fake_index = FakeIndexClient()
    embedding = MockEmbeddingProvider(dimension=DIMENSIONS, model_id=MODEL)
    provider = AzureSearchProvider(
        embedding_provider=embedding,
        search_client=cast(SearchClient, fake_search),
        index_client=cast(SearchIndexClient, fake_index),
        config=config,
        clock=lambda: FIXED_NOW,
    )
    await provider.ensure_index(embedding_model_id=MODEL)
    return _Flow(
        provider=provider,
        fake_search=fake_search,
        repository=MockDocumentRepository(),
        embedding=embedding,
        config=config,
    )


async def _ingest(
    flow: _Flow,
    *,
    document_id: str,
    version_id: str,
    metadata: DocumentMetadata,
    content: bytes,
) -> IngestionOutcome:
    upload = validate_submission(
        metadata=metadata,
        filename="procedure.txt",
        media_type="text/plain",
        content=content,
    )
    document, version = build_stored_document(
        upload,
        document_id=document_id,
        version_id=version_id,
        created_at=FIXED_NOW,
    )
    await flow.repository.create_document(document, version)
    pipeline = IngestionPipeline(
        parser=PlainTextDocumentParser(),
        embedding_provider=flow.embedding,
        repository=flow.repository,
        search_provider=flow.provider,
        settings=IngestionSettings(
            pipeline_version="mvp-1",
            chunk_max_tokens=100,
            embedding_model_id=MODEL,
            embedding_dimensions=DIMENSIONS,
            business_timezone="UTC",
        ),
        clock=lambda: FIXED_NOW,
    )
    return await pipeline.process(version.version_id, content)


def _return_indexed_documents(flow: _Flow) -> None:
    def handler(_kwargs: dict[str, Any]) -> list[FakeSearchHit]:
        return [
            FakeSearchHit(document, score=1.4, reranker_score=3.6)
            for document in flow.fake_search.uploaded_documents.values()
        ]

    flow.fake_search.set_search_handler(handler)


def test_plain_text_ingestion_and_retrieval_flow_preserves_authorization_and_provenance() -> None:
    async def scenario() -> None:
        flow = await _build_flow()
        content = (
            "SECTION 1 Pressure Inspection\n\n"
            "ตรวจสอบแรงดันและบันทึกผลในแบบฟอร์ม PUMP-001\n"
            "Record inspection pressure results.\n"
        ).encode()
        metadata = make_metadata(
            title="Inspection Procedure",
            department="operations",
            classification=Classification.CONFIDENTIAL,
            language=DocumentLanguage.MIXED,
            effective_from=date(2026, 1, 1),
        )

        outcome = await _ingest(
            flow,
            document_id="doc-flow-001",
            version_id="ver-flow-001",
            metadata=metadata,
            content=content,
        )

        assert outcome.status is DocumentStatus.ACTIVE
        assert outcome.chunks_indexed >= 1
        assert len(flow.fake_search.uploaded_documents) == outcome.chunks_indexed
        stored = await flow.repository.get_version("ver-flow-001")
        assert stored is not None
        assert stored.status is DocumentStatus.ACTIVE
        assert stored.indexed_at == FIXED_NOW
        for record in flow.fake_search.uploaded_documents.values():
            assert record["embedding_model_id"] == MODEL
            assert len(cast(list[float], record["content_vector"])) == DIMENSIONS
            assert "inspection" in cast(str, record["lexical_text"])

        _return_indexed_documents(flow)
        orchestrator = RetrievalOrchestrator(
            search_provider=flow.provider,
            repository=flow.repository,
            config=flow.config,
            clock=lambda: FIXED_NOW,
        )

        allowed = await orchestrator.search(
            "ตรวจสอบแรงดัน PUMP-001",
            make_user_context(
                principal_id="user-flow-001",
                roles=("employee",),
                department="operations",
            ),
        )

        assert len(allowed) == outcome.chunks_indexed
        assert [result.rank for result in allowed] == list(range(1, len(allowed) + 1))
        assert all(result.score == 3.6 for result in allowed)
        assert all(result.document_metadata.title == "Inspection Procedure" for result in allowed)
        assert all(result.chunk.document_id == "doc-flow-001" for result in allowed)
        assert "ตรวจสอบแรงดัน" in allowed[0].chunk.text
        search_call = flow.fake_search.search_calls[0]
        assert search_call["search_fields"] == ["lexical_text"]
        assert search_call["query_type"] == "semantic"
        assert "vector_queries" in search_call
        assert "classification eq 'Confidential'" in search_call["filter"]

        denied = await orchestrator.search(
            "pressure",
            make_user_context(
                principal_id="user-flow-002",
                roles=("employee",),
                department="finance",
            ),
        )
        no_role = await orchestrator.search(
            "pressure",
            make_user_context(
                principal_id="user-flow-003",
                roles=(),
                department="operations",
            ),
        )

        assert denied == []
        assert no_role == []
        assert len(flow.fake_search.search_calls) == 2

    asyncio.run(scenario())


def test_future_effective_document_is_indexed_but_not_retrieved() -> None:
    async def scenario() -> None:
        flow = await _build_flow()
        metadata = make_metadata(
            department="operations",
            classification=Classification.INTERNAL,
            effective_from=date(2026, 7, 1),
        )
        content = b"SECTION 1 Future Policy\n\nFuture effective procedure text.\n"

        outcome = await _ingest(
            flow,
            document_id="doc-future-001",
            version_id="ver-future-001",
            metadata=metadata,
            content=content,
        )

        assert outcome.status is DocumentStatus.INDEXED
        assert outcome.chunks_indexed >= 1
        stored = await flow.repository.get_version("ver-future-001")
        assert stored is not None
        assert stored.status is DocumentStatus.INDEXED
        assert stored.indexed_at == FIXED_NOW

        _return_indexed_documents(flow)
        orchestrator = RetrievalOrchestrator(
            search_provider=flow.provider,
            config=flow.config,
            clock=lambda: FIXED_NOW,
        )
        results = await orchestrator.search(
            "future policy",
            make_user_context(
                principal_id="user-future-001",
                roles=("employee",),
                department="operations",
            ),
        )

        assert results == []
        assert len(flow.fake_search.search_calls) == 1

    asyncio.run(scenario())
