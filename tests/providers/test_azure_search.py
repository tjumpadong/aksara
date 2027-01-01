import asyncio
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, cast

import pytest
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient

from aksara.domain.enums import Classification, DocumentLanguage
from aksara.domain.errors import EmbeddingProviderError, SearchProviderError
from aksara.domain.models import DocumentMetadata, SearchResult
from aksara.ingestion.errors import EmbeddingModelMismatchError
from aksara.interfaces.embeddings import EmbeddingProvider
from aksara.interfaces.search import SearchQuery
from aksara.providers.azure_search import (
    AzureSearchProvider,
    IndexIdentity,
    build_index_schema,
)
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.diagnostics import (
    DENSE_UNAVAILABLE,
    RERANKER_UNAVAILABLE,
    SearchDiagnostics,
)
from aksara.retrieval.filters import SearchFilterCompiler
from aksara.retrieval.mapping import map_indexed_chunk
from aksara.retrieval.normalization import ThaiLexicalProcessor
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.providers.fake_azure import (
    FakeIndexClient,
    FakeIndexingResult,
    FakeSearchClient,
    FakeSearchError,
    FakeSearchHit,
)
from tests.support.builders import (
    make_chunk,
    make_indexed_chunk,
    make_metadata,
    make_user_context,
)
from tests.support.vectors import deterministic_vector

FIXED_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
TOKENIZER = ThaiLexicalProcessor(engine="newmm")


def _config(
    *,
    business_timezone: str = "UTC",
    embedding_dimensions: int = 8,
    search_candidate_limit: int = 5,
    search_rerank_min_score: float = 2.0,
    retrieval_result_limit: int = 5,
    search_timeout_seconds: float = 1.0,
    search_max_retries: int = 1,
    embedding_timeout_seconds: float = 1.0,
    embedding_max_retries: int = 0,
) -> RetrievalConfig:
    return RetrievalConfig(
        business_timezone=business_timezone,
        thai_tokenizer_engine="newmm",
        embedding_dimensions=embedding_dimensions,
        search_candidate_limit=search_candidate_limit,
        search_rerank_min_score=search_rerank_min_score,
        retrieval_result_limit=retrieval_result_limit,
        search_timeout_seconds=search_timeout_seconds,
        search_max_retries=search_max_retries,
        embedding_timeout_seconds=embedding_timeout_seconds,
        embedding_max_retries=embedding_max_retries,
    )


def _identity(
    *,
    model_id: str = "fake-embedding-v1",
    dimensions: int = 8,
    tokenizer_version: str | None = None,
) -> IndexIdentity:
    return IndexIdentity(
        embedding_model_id=model_id,
        embedding_dimensions=dimensions,
        tokenizer_config_version=tokenizer_version or TOKENIZER.tokenizer_config_version,
    )


def _index(config: RetrievalConfig | None = None) -> Any:
    resolved = config if config is not None else _config()
    return build_index_schema(config=resolved, identity=_identity())


def _document(
    *,
    chunk_id: str = "chunk-a",
    document_id: str = "doc-a",
    version_id: str = "ver-a",
    text: str = "ลาป่วย ต้องแจ้งหัวหน้างาน",
    metadata: DocumentMetadata | None = None,
    document_language: DocumentLanguage = DocumentLanguage.ENGLISH,
) -> dict[str, object]:
    resolved_metadata = metadata if metadata is not None else make_metadata()
    chunk = make_chunk(
        chunk_id=chunk_id,
        document_id=document_id,
        version_id=version_id,
        version=1,
        text=text,
        language=document_language,
        end_offset=len(text),
        start_offset=0,
    )
    indexed = make_indexed_chunk(chunk, resolved_metadata, [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8])
    return map_indexed_chunk(indexed, lexical_processor=TOKENIZER)


def _provider(
    *,
    config: RetrievalConfig | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    search_handler: Callable[[dict[str, Any]], list[FakeSearchHit]] | None = None,
    index: Any | None = None,
    diagnostics: list[SearchDiagnostics] | None = None,
    clock: Callable[[], datetime] | None = None,
    upload_results: list[FakeIndexingResult] | None = None,
    upload_error: Exception | None = None,
) -> tuple[AzureSearchProvider, FakeSearchClient, FakeIndexClient]:
    resolved_config = config if config is not None else _config()
    fake_search = FakeSearchClient(
        search_handler=search_handler,
        upload_results=upload_results,
        upload_error=upload_error,
    )
    fake_index = FakeIndexClient(index=index if index is not None else _index(resolved_config))
    sink = diagnostics.append if diagnostics is not None else None
    provider = AzureSearchProvider(
        embedding_provider=embedding_provider or MockEmbeddingProvider(dimension=8),
        search_client=cast(SearchClient, fake_search),
        index_client=cast(SearchIndexClient, fake_index),
        config=resolved_config,
        diagnostics_sink=sink,
        clock=clock if clock is not None else (lambda: FIXED_NOW),
    )
    return provider, fake_search, fake_index


def _query(
    query: str = "ลาป่วย ต้องแจ้งหัวหน้างาน",
    *,
    user_roles: tuple[str, ...] = ("employee",),
    department: str | None = "operations",
    limit: int = 5,
) -> SearchQuery:
    return SearchQuery(
        query=query,
        user_context=make_user_context(roles=user_roles, department=department),
        limit=limit,
    )


def test_build_index_schema_contains_required_fields_vector_and_semantic_configuration() -> None:
    config = _config()
    schema = build_index_schema(config=config, identity=_identity())

    fields = {field.name: field for field in schema.fields}
    assert fields["chunk_id"].key is True
    assert fields["classification"].filterable is True
    assert fields["department"].filterable is True
    assert fields["effective_from"].filterable is True
    assert fields["effective_to"].filterable is True
    assert fields["lexical_text"].searchable is True
    assert fields["content_vector"].vector_search_dimensions == 8
    assert fields["content_vector"].vector_search_profile_name == "aksara-hnsw-profile"
    assert schema.vector_search is not None
    assert schema.vector_search.algorithms is not None
    assert schema.vector_search.algorithms[0].kind == "hnsw"
    assert schema.vector_search.profiles is not None
    assert schema.vector_search.profiles[0].name == "aksara-hnsw-profile"
    assert schema.semantic_search is not None
    assert schema.semantic_search.default_configuration_name == "aksara-semantic"
    assert schema.semantic_search.configurations is not None
    assert schema.semantic_search.configurations[0].name == "aksara-semantic"
    assert IndexIdentity.from_description(schema.description) == _identity()


def test_ensure_index_creates_or_updates_index_with_identity_metadata() -> None:
    provider, _, fake_index = _provider()
    fake_index.index = None

    asyncio.run(provider.ensure_index(embedding_model_id="fake-embedding-v1"))

    assert len(fake_index.created_indices) == 1
    created = fake_index.created_indices[0]
    assert created.name == "aksara-chunks"
    identity = IndexIdentity.from_description(created.description)
    assert identity.embedding_model_id == "fake-embedding-v1"


def test_index_chunks_maps_derived_fields_and_upserts_idempotently() -> None:
    provider, fake_search, _ = _provider()
    chunk = make_chunk(chunk_id="chunk-a", text="ตรวจสอบ PUMP-001")
    metadata = make_metadata(classification=Classification.CONFIDENTIAL)
    indexed = make_indexed_chunk(chunk, metadata, [0.1] * 8)
    replacement = make_indexed_chunk(chunk, metadata, [0.9] * 8)

    asyncio.run(provider.index_chunks([indexed, indexed]))
    asyncio.run(provider.index_chunks([replacement]))

    assert len(fake_search.upload_calls) == 2
    first_document = fake_search.upload_calls[0][0]
    assert first_document["chunk_id"] == "chunk-a"
    assert first_document["lexical_text"] == "ตรวจสอบ pump-001"
    assert first_document["embedding_model_id"] == "fake-embedding-v1"
    assert first_document["tokenizer_config_version"] == TOKENIZER.tokenizer_config_version
    assert first_document["content_vector"] == [0.1] * 8
    assert first_document["text"] == "ตรวจสอบ PUMP-001"
    assert list(fake_search.uploaded_documents) == ["chunk-a"]
    assert fake_search.uploaded_documents["chunk-a"]["content_vector"] == [0.9] * 8


def test_index_chunks_fails_closed_on_model_dimension_or_tokenizer_mismatch() -> None:
    provider, fake_search, _ = _provider()
    chunk = make_chunk(chunk_id="chunk-a")
    metadata = make_metadata()

    bad_model = make_indexed_chunk(chunk, metadata, [0.1] * 8, embedding_model_id="other-model")
    with pytest.raises(SearchProviderError):
        asyncio.run(provider.index_chunks([bad_model]))
    bad_dimension = make_indexed_chunk(chunk, metadata, [0.1] * 4)
    with pytest.raises(SearchProviderError):
        asyncio.run(provider.index_chunks([bad_dimension]))
    mismatch_index = _index()
    mismatch_index.description = _identity(tokenizer_version="old-tokenizer").to_description()
    mismatch_provider, _, _ = _provider(index=mismatch_index)
    with pytest.raises(SearchProviderError):
        asyncio.run(
            mismatch_provider.index_chunks([make_indexed_chunk(chunk, metadata, [0.1] * 8)])
        )
    assert fake_search.upload_calls == []


def test_index_chunks_raises_when_backend_reports_partial_failure() -> None:
    provider, _, _ = _provider(
        upload_results=[FakeIndexingResult(key="chunk-a", succeeded=False, status_code=400)]
    )

    with pytest.raises(SearchProviderError):
        asyncio.run(
            provider.index_chunks(
                [make_indexed_chunk(make_chunk(chunk_id="chunk-a"), make_metadata(), [0.1] * 8)]
            )
        )


def test_search_runs_authorized_hybrid_semantic_query_and_maps_results() -> None:
    provider_embedding = MockEmbeddingProvider(dimension=8)
    document = _document(
        chunk_id="chunk-th-001",
        metadata=make_metadata(
            title="นโยบายการลา",
            department="operations",
            classification=Classification.INTERNAL,
            source_reference="synthetic-hr-policy-001",
        ),
    )
    provider, fake_search, _ = _provider(
        embedding_provider=provider_embedding,
        search_handler=lambda _kwargs: [FakeSearchHit(document, score=0.5, reranker_score=3.25)],
    )

    results = asyncio.run(provider.search(_query()))

    assert len(results) == 1
    result = results[0]
    assert isinstance(result, SearchResult)
    assert result.chunk.chunk_id == "chunk-th-001"
    assert result.document_metadata.source_reference == "synthetic-hr-policy-001"
    assert result.document_metadata.title == "นโยบายการลา"
    assert result.score == 3.25
    assert result.rank == 1
    assert provider_embedding.requests == [("ลาป่วย ต้องแจ้งหัวหน้างาน",)]

    call = fake_search.search_calls[0]
    assert call["search_text"] == TOKENIZER.lexical_text("ลาป่วย ต้องแจ้งหัวหน้างาน")
    assert call["search_fields"] == ["lexical_text"]
    assert call["search_mode"] == "any"
    assert call["query_type"] == "semantic"
    assert call["semantic_configuration_name"] == "aksara-semantic"
    assert call["semantic_query"] == "ลาป่วย ต้องแจ้งหัวหน้างาน"
    assert call["semantic_error_mode"] == "partial"
    assert call["vector_filter_mode"] == "preFilter"
    assert call["top"] == 5
    assert (
        call["filter"]
        == SearchFilterCompiler(timezone=_config().timezone)
        .compile(
            make_user_context(department="operations"),
            today=date(2026, 6, 1),
        )
        .expression
    )
    vector_queries = call["vector_queries"]
    assert len(vector_queries) == 1
    assert vector_queries[0].k_nearest_neighbors == 5
    assert vector_queries[0].fields == "content_vector"


def test_search_vector_query_preserves_query_embedding_values() -> None:
    embedding = MockEmbeddingProvider(dimension=8)
    provider, fake_search, _ = _provider(
        embedding_provider=embedding,
        search_handler=lambda _kwargs: [],
    )

    asyncio.run(provider.search(_query()))

    vector_query = fake_search.search_calls[0]["vector_queries"][0]
    assert vector_query.fields == "content_vector"
    assert vector_query.k_nearest_neighbors == 5
    assert len(vector_query.vector) == 8
    assert vector_query.as_dict()["vector"] == vector_query.vector
    assert vector_query.vector == list(deterministic_vector("ลาป่วย ต้องแจ้งหัวหน้างาน", dimension=8))


def test_search_degrades_to_lexical_only_when_query_embedding_fails() -> None:
    diagnostics: list[SearchDiagnostics] = []
    failing_embedding = MockEmbeddingProvider(
        dimension=8,
        fail_with=EmbeddingProviderError("embedding unavailable"),
    )
    document = _document(chunk_id="chunk-lexical")
    provider, fake_search, _ = _provider(
        embedding_provider=failing_embedding,
        search_handler=lambda _kwargs: [FakeSearchHit(document, score=4.2, reranker_score=3.1)],
        diagnostics=diagnostics,
    )

    results = asyncio.run(provider.search(_query()))

    assert [result.chunk.chunk_id for result in results] == ["chunk-lexical"]
    assert results[0].score == 3.1
    call = fake_search.search_calls[0]
    assert "vector_queries" not in call
    assert "vector_filter_mode" not in call
    assert (
        call["filter"]
        == SearchFilterCompiler(timezone=_config().timezone)
        .compile(
            make_user_context(department="operations"),
            today=date(2026, 6, 1),
        )
        .expression
    )
    assert DENSE_UNAVAILABLE in diagnostics[0].degraded_flags


def test_search_raises_on_embedding_model_or_dimension_mismatch_without_fallback() -> None:
    wrong_model = MockEmbeddingProvider(dimension=8, model_id="different-model")
    provider, fake_search, _ = _provider(embedding_provider=wrong_model)
    with pytest.raises(SearchProviderError) as model_error:
        asyncio.run(provider.search(_query()))
    assert model_error.value.code == "search_provider_unavailable"
    assert fake_search.search_calls == []

    wrong_dimensions = MockEmbeddingProvider(dimension=4)
    provider, fake_search, _ = _provider(embedding_provider=wrong_dimensions)
    with pytest.raises(SearchProviderError):
        asyncio.run(provider.search(_query()))
    assert fake_search.search_calls == []

    mismatch_embedding = MockEmbeddingProvider(
        dimension=8,
        fail_with=EmbeddingModelMismatchError("embedding model mismatch"),
    )
    provider, fake_search, _ = _provider(embedding_provider=mismatch_embedding)
    with pytest.raises(SearchProviderError):
        asyncio.run(provider.search(_query()))
    assert fake_search.search_calls == []


def test_search_retries_transient_embedding_failure_before_lexical_fallback() -> None:
    failing_embedding = MockEmbeddingProvider(
        dimension=8,
        fail_with=EmbeddingProviderError("embedding unavailable"),
    )
    document = _document(chunk_id="chunk-lexical-retry")
    provider, fake_search, _ = _provider(
        config=_config(embedding_max_retries=2),
        embedding_provider=failing_embedding,
        search_handler=lambda _kwargs: [FakeSearchHit(document, score=4.2, reranker_score=3.1)],
    )

    results = asyncio.run(provider.search(_query()))

    assert [result.chunk.chunk_id for result in results] == ["chunk-lexical-retry"]
    assert len(failing_embedding.requests) == 3
    assert len(fake_search.search_calls) == 1
    assert "vector_queries" not in fake_search.search_calls[0]


def test_search_falls_back_to_lexical_when_vector_query_is_rejected() -> None:
    diagnostics: list[SearchDiagnostics] = []
    document = _document(chunk_id="chunk-vector-fallback")

    def handler(kwargs: dict[str, Any]) -> list[FakeSearchHit]:
        if "vector_queries" in kwargs:
            raise FakeSearchError("vector query rejected", status_code=400)
        return [FakeSearchHit(document, score=5.0, reranker_score=3.0)]

    provider, fake_search, _ = _provider(search_handler=handler, diagnostics=diagnostics)

    results = asyncio.run(provider.search(_query()))

    assert [result.chunk.chunk_id for result in results] == ["chunk-vector-fallback"]
    assert len(fake_search.search_calls) == 2
    assert "vector_queries" not in fake_search.search_calls[1]
    assert DENSE_UNAVAILABLE in diagnostics[0].degraded_flags


def test_search_uses_rrf_fallback_when_reranker_scores_are_missing_or_invalid() -> None:
    diagnostics: list[SearchDiagnostics] = []
    first = _document(chunk_id="chunk-b")
    second = _document(chunk_id="chunk-a")
    provider, _, _ = _provider(
        search_handler=lambda _kwargs: [
            FakeSearchHit(first, score=0.7, reranker_score=None),
            FakeSearchHit(second, score=0.9, reranker_score=4.5),
        ],
        diagnostics=diagnostics,
    )

    results = asyncio.run(provider.search(_query()))

    assert [result.chunk.chunk_id for result in results] == ["chunk-a", "chunk-b"]
    assert [result.score for result in results] == [0.9, 0.7]
    assert RERANKER_UNAVAILABLE in diagnostics[0].degraded_flags


def test_search_retries_without_semantic_ranker_when_semantic_query_fails() -> None:
    diagnostics: list[SearchDiagnostics] = []
    document = _document(chunk_id="chunk-rrf")

    def handler(kwargs: dict[str, Any]) -> list[FakeSearchHit]:
        if kwargs.get("query_type") == "semantic":
            raise FakeSearchError("semantic ranker unavailable", status_code=400)
        return [FakeSearchHit(document, score=0.6, reranker_score=None)]

    provider, fake_search, _ = _provider(search_handler=handler, diagnostics=diagnostics)

    results = asyncio.run(provider.search(_query()))

    assert [result.chunk.chunk_id for result in results] == ["chunk-rrf"]
    assert len(fake_search.search_calls) == 2
    fallback_call = fake_search.search_calls[1]
    assert "query_type" not in fallback_call
    assert "semantic_configuration_name" not in fallback_call
    assert "semantic_query" not in fallback_call
    assert "vector_queries" in fallback_call
    assert RERANKER_UNAVAILABLE in diagnostics[0].degraded_flags


def test_search_service_failure_retries_then_raises_without_unfiltered_fallback() -> None:
    attempts = 0

    def handler(_kwargs: dict[str, Any]) -> list[FakeSearchHit]:
        nonlocal attempts
        attempts += 1
        raise FakeSearchError("service unavailable", status_code=503)

    provider, fake_search, _ = _provider(search_handler=handler)

    with pytest.raises(SearchProviderError):
        asyncio.run(provider.search(_query()))
    assert attempts == 2
    assert len(fake_search.search_calls) == 2
    assert all("vector_queries" in call for call in fake_search.search_calls)


def test_search_returns_empty_list_for_no_candidates() -> None:
    provider, _, _ = _provider(search_handler=lambda _kwargs: [])

    assert asyncio.run(provider.search(_query())) == []


def test_search_drops_unauthorized_or_expired_records_returned_by_backend() -> None:
    confidential = _document(
        chunk_id="chunk-conf",
        metadata=make_metadata(
            classification=Classification.CONFIDENTIAL,
            department="finance",
        ),
    )
    expired = _document(
        chunk_id="chunk-expired",
        metadata=make_metadata(
            effective_from=date(2025, 1, 1),
            effective_to=date(2025, 12, 31),
        ),
    )
    allowed = _document(chunk_id="chunk-allowed")
    provider, _, _ = _provider(
        search_handler=lambda _kwargs: [
            FakeSearchHit(confidential, score=0.9, reranker_score=3.9),
            FakeSearchHit(expired, score=0.8, reranker_score=3.8),
            FakeSearchHit(allowed, score=0.7, reranker_score=3.7),
        ]
    )

    results = asyncio.run(provider.search(_query()))

    assert [result.chunk.chunk_id for result in results] == ["chunk-allowed"]
    assert [result.rank for result in results] == [1]


def test_search_raises_on_record_identity_mismatch() -> None:
    document = _document(chunk_id="chunk-model")
    document["embedding_model_id"] = "other-model"
    provider, _, _ = _provider(
        search_handler=lambda _kwargs: [FakeSearchHit(document, score=0.8, reranker_score=3.0)]
    )

    with pytest.raises(SearchProviderError):
        asyncio.run(provider.search(_query()))


def test_search_denies_callers_without_query_role_without_issuing_query() -> None:
    diagnostics: list[SearchDiagnostics] = []
    embedding = MockEmbeddingProvider(dimension=8)
    provider, fake_search, _ = _provider(
        embedding_provider=embedding,
        diagnostics=diagnostics,
    )

    results = asyncio.run(
        provider.search(_query(user_roles=("platform_operator",), department="operations"))
    )

    assert results == []
    assert fake_search.search_calls == []
    assert embedding.requests == []
    assert diagnostics[0].outcome == "denied"


def test_search_uses_configured_business_timezone_for_effective_date_filter() -> None:
    provider, fake_search, _ = _provider(
        config=_config(business_timezone="Asia/Bangkok"),
        clock=lambda: datetime(2026, 6, 1, 18, 30, tzinfo=UTC),
    )

    asyncio.run(provider.search(_query()))

    assert "effective_from le 2026-06-02T00:00:00Z" in fake_search.search_calls[0]["filter"]


def test_search_fails_closed_when_index_is_missing_or_identity_is_invalid() -> None:
    provider, fake_search, fake_index = _provider()
    fake_index.index = None
    with pytest.raises(SearchProviderError):
        asyncio.run(provider.search(_query()))
    assert fake_search.search_calls == []

    invalid_provider, _, invalid_index = _provider()
    assert invalid_index.index is not None
    invalid_index.index.description = "not-aksara-identity"
    with pytest.raises(SearchProviderError):
        asyncio.run(invalid_provider.search(_query()))


def test_search_fails_closed_when_index_tokenizer_configuration_differs() -> None:
    mismatched_index = _index()
    mismatched_index.description = _identity(tokenizer_version="old-tokenizer").to_description()
    provider, fake_search, _ = _provider(index=mismatched_index)

    with pytest.raises(SearchProviderError):
        asyncio.run(provider.search(_query()))
    assert fake_search.search_calls == []


def test_diagnostics_record_ids_counts_timings_and_no_query_or_content() -> None:
    diagnostics: list[SearchDiagnostics] = []
    document = _document(
        chunk_id="chunk-opaque-001",
        text="ข้อความลับเฉพาะสำหรับทดสอบ",
        metadata=make_metadata(title="หัวข้อเอกสารลับ"),
    )
    provider, _, _ = _provider(
        search_handler=lambda _kwargs: [FakeSearchHit(document, score=0.5, reranker_score=3.2)],
        diagnostics=diagnostics,
    )

    asyncio.run(provider.search(_query("ลาป่วย ต้องแจ้งหัวหน้างาน")))

    trace = diagnostics[0]
    serialized = repr(trace)
    assert trace.outcome == "ok"
    assert trace.returned_count == 1
    assert trace.filter_hash
    assert trace.stage_timings_ms
    assert trace.scores[0].chunk_id == "chunk-opaque-001"
    assert "ลาป่วย" not in serialized
    assert "ข้อความลับ" not in serialized
    assert "หัวข้อเอกสารลับ" not in serialized


def test_search_does_not_issue_query_for_whitespace_only_input() -> None:
    provider, fake_search, _ = _provider()

    results = asyncio.run(provider.search(_query("   ")))

    assert results == []
    assert fake_search.search_calls == []


def test_search_reads_sdk_search_score_metadata_keys() -> None:
    document = _document(chunk_id="chunk-sdk-keys")
    document["@search.score"] = 0.8
    document["@search.reranker_score"] = 3.4
    provider, _, _ = _provider(
        search_handler=lambda _kwargs: [FakeSearchHit(document, score=None, reranker_score=None)]
    )

    results = asyncio.run(provider.search(_query()))

    assert len(results) == 1
    assert results[0].score == 3.4
    assert results[0].rank == 1


def test_english_query_retrieves_thai_document_through_shared_semantic_path() -> None:
    thai_metadata = make_metadata(
        title="ขั้นตอนการตรวจสอบอุปกรณ์",
        department="operations",
        language=DocumentLanguage.THAI,
    )
    thai_document = _document(
        chunk_id="chunk-thai-cross-language",
        text="ตรวจสอบแรงดันและบันทึกผลในแบบฟอร์ม",
        metadata=thai_metadata,
        document_language=DocumentLanguage.THAI,
    )
    embedding = MockEmbeddingProvider(dimension=8)
    provider, fake_search, _ = _provider(
        embedding_provider=embedding,
        search_handler=lambda _kwargs: [
            FakeSearchHit(thai_document, score=0.4, reranker_score=3.2)
        ],
    )

    results = asyncio.run(provider.search(_query("pressure reading procedure")))

    assert [result.chunk.chunk_id for result in results] == ["chunk-thai-cross-language"]
    assert results[0].document_metadata.language is DocumentLanguage.THAI
    assert embedding.requests == [("pressure reading procedure",)]
    call = fake_search.search_calls[0]
    assert call["semantic_query"] == "pressure reading procedure"
    assert "vector_queries" in call
