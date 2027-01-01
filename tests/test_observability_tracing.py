import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, cast

from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from fastapi.testclient import TestClient
from opentelemetry import trace

from aksara.config import Settings
from aksara.domain.enums import DocumentStatus
from aksara.domain.errors import EmbeddingProviderError
from aksara.domain.models import DocumentVersion, SearchResult, UserContext
from aksara.generation.config import RagConfig
from aksara.ingestion.chunker import DeterministicTextChunker
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionPipeline, IngestionSettings
from aksara.interfaces.embeddings import EmbeddingProvider, EmbeddingResult
from aksara.interfaces.search import SearchQuery
from aksara.main import create_app
from aksara.middleware import request_id_context
from aksara.providers.azure_search import AzureSearchProvider, IndexIdentity, build_index_schema
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.mapping import map_indexed_chunk
from aksara.retrieval.normalization import ThaiLexicalProcessor
from aksara.retrieval.orchestrator import RetrievalOrchestrator
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.providers.fake_azure import FakeIndexClient, FakeSearchClient, FakeSearchHit
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_indexed_chunk,
    make_metadata,
    make_user_context,
)
from tests.support.rag import build_service, default_user, setup_repository
from tests.support.telemetry import (
    capture_logs,
    counter_total,
    finished_spans,
    formatted_logs,
    histogram_totals,
    json_logs,
    metric_data,
    reset_spans,
)

FIXED_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
CANARY_CONTENT = (
    b"1 Purpose\n\n"
    b"CANARY-DOCUMENT-CONTENT reimbursement policy text.\n\n"
    b"2 Scope\n\n"
    b"It applies to all employees.\n"
)
CANARY_TITLE = "CANARY-DOCUMENT-TITLE"


def _ingestion_settings(**overrides: object) -> IngestionSettings:
    values: dict[str, object] = {
        "embedding_model_id": "fake-embedding-v1",
        "embedding_dimensions": 4,
        "embedding_batch_size": 2,
        "chunk_max_tokens": 200,
        "max_attempts": 3,
        "retry_base_seconds": 1.0,
        "retry_max_seconds": 4.0,
        "retry_jitter_ratio": 0.0,
    }
    values.update(overrides)
    return IngestionSettings(**cast(Any, values))


def _stored_version(content: bytes = CANARY_CONTENT) -> DocumentVersion:
    return make_document_version(
        status=DocumentStatus.STORED,
        content=content,
        metadata=make_metadata(title=CANARY_TITLE),
    )


def _repository_with(version: DocumentVersion) -> MockDocumentRepository:
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    return repository


async def _no_sleep(_: float) -> None:
    return None


def _pipeline(
    repository: MockDocumentRepository,
    *,
    embedding_provider: EmbeddingProvider | None = None,
    settings: IngestionSettings | None = None,
) -> IngestionPipeline:
    return IngestionPipeline(
        parser=PlainTextDocumentParser(),
        embedding_provider=embedding_provider
        or MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1"),
        repository=repository,
        search_provider=MockSearchProvider(),
        chunker=DeterministicTextChunker(),
        settings=settings or _ingestion_settings(),
        clock=lambda: FIXED_NOW,
        sleep=_no_sleep,
        jitter=lambda: 0.0,
    )


def _span_by_name(spans: tuple[Any, ...], name: str) -> Any:
    matches = [span for span in spans if span.name == name]
    assert matches, f"span {name!r} not found in {[span.name for span in spans]}"
    return matches[-1]


def _assert_no_canary_in_spans(spans: tuple[Any, ...]) -> None:
    for span in spans:
        serialized = repr(dict(span.attributes or {}))
        assert "CANARY" not in serialized


def test_ingestion_emits_correlated_spans_logs_and_metrics_without_content() -> None:
    version = _stored_version()
    repository = _repository_with(version)
    pipeline = _pipeline(repository)
    before_duration, _ = histogram_totals("aksara.ingestion.duration", {"outcome": "active"})
    before_parse, _ = histogram_totals(
        "aksara.ingestion.stage.duration", {"stage": "parse", "outcome": "success"}
    )
    before_embedding, _ = histogram_totals(
        "aksara.embedding.duration",
        {"model_id": "fake-embedding-v1", "outcome": "success"},
    )
    reset_spans()

    with capture_logs() as records:
        outcome = asyncio.run(pipeline.process(version.version_id, CANARY_CONTENT))

    assert outcome.status is DocumentStatus.ACTIVE
    formatted = formatted_logs(records)
    assert "CANARY-DOCUMENT-CONTENT" not in formatted
    assert CANARY_TITLE not in formatted
    entries = json_logs(records)
    started = [item for item in entries if item["message"] == "ingestion.started"]
    assert len(started) == 1
    request_id = started[0]["request_id"]
    assert request_id != "-"
    assert len(request_id) == 32
    assert started[0]["version_id"] == version.version_id

    parse_log = next(item for item in entries if item["message"] == "ingestion.parse.completed")
    assert parse_log["stage"] == "parse"
    assert parse_log["page_count"] == 0
    assert parse_log["duration_ms"] >= 0
    chunk_log = next(item for item in entries if item["message"] == "ingestion.chunk.completed")
    assert chunk_log["stage"] == "chunk"
    assert chunk_log["chunk_count"] == outcome.chunks_indexed
    embedding_log = next(
        item for item in entries if item["message"] == "ingestion.embedding.completed"
    )
    assert embedding_log["stage"] == "embedding"
    assert embedding_log["model_id"] == "fake-embedding-v1"
    batcher_log = next(item for item in entries if item["message"] == "embedding.completed")
    assert batcher_log["stage"] == "embedding"
    assert batcher_log["input_count"] == outcome.chunks_indexed
    assert batcher_log["batch_count"] >= 1
    index_log = next(item for item in entries if item["message"] == "ingestion.index.completed")
    assert index_log["stage"] == "index"
    completed = next(item for item in entries if item["message"] == "ingestion.completed")
    assert completed["outcome"] == "active"
    assert completed["attempt"] == 1
    assert completed["chunk_count"] == outcome.chunks_indexed
    assert completed["duration_ms"] >= 0
    ingestion_entries = [item for item in entries if item["logger"] == "aksara.ingestion"]
    assert {item["request_id"] for item in ingestion_entries} == {request_id}
    assert "trace_id" not in ingestion_entries[0] or ingestion_entries[0]["trace_id"] != "-"

    spans = finished_spans()
    names = {span.name for span in spans}
    assert {
        "ingestion.process",
        "ingestion.parse",
        "ingestion.chunk",
        "ingestion.embedding",
        "ingestion.index",
        "embedding.generate",
    } <= names
    process_span = _span_by_name(spans, "ingestion.process")
    assert process_span.attributes["request.id"] == request_id
    assert process_span.attributes["ingestion.outcome"] == "active"
    assert process_span.attributes["ingestion.attempt"] == 1
    trace_id = process_span.context.trace_id
    assert {span.context.trace_id for span in spans} == {trace_id}
    for stage_name in (
        "ingestion.parse",
        "ingestion.chunk",
        "ingestion.embedding",
        "ingestion.index",
    ):
        stage_span = _span_by_name(spans, stage_name)
        assert stage_span.parent is not None
        assert stage_span.parent.span_id == process_span.context.span_id
    embedding_stage = _span_by_name(spans, "ingestion.embedding")
    batcher_span = _span_by_name(spans, "embedding.generate")
    assert batcher_span.parent is not None
    assert batcher_span.parent.span_id == embedding_stage.context.span_id
    _assert_no_canary_in_spans(spans)

    after_duration, _ = histogram_totals("aksara.ingestion.duration", {"outcome": "active"})
    assert after_duration - before_duration == 1
    after_parse, _ = histogram_totals(
        "aksara.ingestion.stage.duration", {"stage": "parse", "outcome": "success"}
    )
    assert after_parse - before_parse == 1
    after_embedding, _ = histogram_totals(
        "aksara.embedding.duration",
        {"model_id": "fake-embedding-v1", "outcome": "success"},
    )
    assert after_embedding - before_embedding == 1
    data = metric_data()
    assert data is not None
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                for point in metric.data.data_points:
                    serialized = repr(dict(point.attributes or {}))
                    assert "CANARY" not in serialized


class _FlakyEmbeddingProvider:
    def __init__(self) -> None:
        self.calls = 0
        self._delegate = MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1")

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        self.calls += 1
        if self.calls == 1:
            raise EmbeddingProviderError("CANARY-EMBEDDING-ERROR")
        return await self._delegate.embed(texts)


def test_ingestion_retry_and_failure_logs_are_correlated_and_safe() -> None:
    version = _stored_version()
    repository = _repository_with(version)
    pipeline = _pipeline(repository, embedding_provider=_FlakyEmbeddingProvider())
    before_retries = counter_total(
        "aksara.retries",
        {"stage": "ingestion", "error_code": "embedding_provider_unavailable"},
    )
    before_errors = counter_total(
        "aksara.errors",
        {"stage": "embedding", "error_code": "embedding_provider_unavailable"},
    )
    reset_spans()

    with capture_logs() as records:
        outcome = asyncio.run(pipeline.process(version.version_id, CANARY_CONTENT))

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.attempts == 2
    formatted = formatted_logs(records)
    assert "CANARY-EMBEDDING-ERROR" not in formatted
    assert "CANARY-DOCUMENT-CONTENT" not in formatted
    entries = json_logs(records)
    retry = [item for item in entries if item["message"] == "ingestion.retry_scheduled"]
    assert len(retry) == 1
    assert retry[0]["attempt"] == 1
    assert retry[0]["error_code"] == "embedding_provider_unavailable"
    assert retry[0]["outcome"] == "retrying"
    stage_failed = [item for item in entries if item["message"] == "ingestion.stage_failed"]
    assert stage_failed
    assert stage_failed[0]["stage"] == "embedding"
    assert stage_failed[0]["error_code"] == "embedding_provider_unavailable"
    ingestion_entries = [item for item in entries if item["logger"] == "aksara.ingestion"]
    assert all(item["request_id"] != "-" for item in ingestion_entries)
    assert len({item["request_id"] for item in ingestion_entries}) == 1
    completed = next(item for item in entries if item["message"] == "ingestion.completed")
    assert completed["outcome"] == "active"
    assert completed["attempt"] == 2

    spans = finished_spans()
    process_span = _span_by_name(spans, "ingestion.process")
    assert process_span.attributes["ingestion.attempt"] == 2
    assert any(
        span.name == "ingestion.embedding" and span.attributes.get("ingestion.outcome") == "error"
        for span in spans
    )
    _assert_no_canary_in_spans(spans)
    assert (
        counter_total(
            "aksara.retries",
            {"stage": "ingestion", "error_code": "embedding_provider_unavailable"},
        )
        - before_retries
        == 1
    )
    assert (
        counter_total(
            "aksara.errors",
            {"stage": "embedding", "error_code": "embedding_provider_unavailable"},
        )
        - before_errors
        == 1
    )


def test_ingestion_permanent_failure_emits_safe_error_log_and_metrics() -> None:
    content = b"   \n"
    version = _stored_version(content=content)
    repository = _repository_with(version)
    pipeline = _pipeline(repository)
    before_failed, _ = histogram_totals("aksara.ingestion.duration", {"outcome": "failed"})
    before_errors = counter_total(
        "aksara.errors", {"stage": "ingestion", "error_code": "empty_document"}
    )

    with capture_logs() as records:
        outcome = asyncio.run(pipeline.process(version.version_id, content))

    assert outcome.status is DocumentStatus.FAILED
    assert outcome.failure is not None
    assert outcome.failure.code == "empty_document"
    entries = json_logs(records)
    failed = [item for item in entries if item["message"] == "ingestion.failed"]
    assert failed
    assert failed[-1]["outcome"] == "failed"
    assert failed[-1]["error_code"] == "empty_document"
    stage_failed = [item for item in entries if item["message"] == "ingestion.stage_failed"]
    assert stage_failed[0]["stage"] == "parse"
    assert stage_failed[0]["error_code"] == "empty_document"
    after_failed, _ = histogram_totals("aksara.ingestion.duration", {"outcome": "failed"})
    assert after_failed - before_failed == 1
    assert (
        counter_total("aksara.errors", {"stage": "ingestion", "error_code": "empty_document"})
        - before_errors
        == 1
    )


async def _resolve_user(token: str) -> UserContext:
    assert token == "test-token"
    return default_user()


def test_api_question_trace_correlates_auth_retrieval_and_generation(
    sample_results: tuple[SearchResult, ...],
) -> None:
    service = build_service(
        search_provider=MockSearchProvider(sample_results),
        repository=setup_repository(sample_results),
        llm_provider=MockLLMProvider(),
        config=RagConfig(llm_retry_base_seconds=0.0),
    )
    app = create_app(
        Settings(_env_file=None, app_env="test"),
        rag_service=service,
        user_context_resolver=_resolve_user,
    )
    canary_question = "CANARY-QUESTION What should be inspected?"
    reset_spans()
    with TestClient(app) as client, capture_logs() as records:
        response = client.post(
            "/api/v1/questions",
            headers={
                "Authorization": "Bearer test-token",
                "X-Request-ID": "obs-api-trace-1",
            },
            json={"question": canary_question},
        )

    assert response.status_code == 200
    assert response.json()["disposition"] == "answered"
    spans = finished_spans()
    names = {span.name for span in spans}
    assert "auth.resolve" in names
    assert {"rag.query", "rag.retrieval", "rag.generation"} <= names
    api_spans = [
        span
        for span in spans
        if span.attributes.get("request.id") == "obs-api-trace-1"
        and span.attributes.get("http.route") == "/api/v1/questions"
        and span.parent is None
    ]
    assert api_spans, f"no API span with request.id in {[span.name for span in spans]}"
    api_span = api_spans[0]
    trace_id = api_span.context.trace_id
    assert trace_id != 0
    assert {span.context.trace_id for span in spans} == {trace_id}
    query_span = _span_by_name(spans, "rag.query")
    assert query_span.attributes["request.id"] == "obs-api-trace-1"
    assert query_span.parent is not None
    assert query_span.parent.span_id == api_span.context.span_id
    retrieval_span = _span_by_name(spans, "rag.retrieval")
    generation_span = _span_by_name(spans, "rag.generation")
    auth_span = _span_by_name(spans, "auth.resolve")
    assert retrieval_span.parent is not None
    assert retrieval_span.parent.span_id == query_span.context.span_id
    assert generation_span.parent is not None
    assert generation_span.parent.span_id == query_span.context.span_id
    assert auth_span.attributes["auth.outcome"] == "authorized"
    assert generation_span.attributes["generation.outcome"] == "success"
    _assert_no_canary_in_spans(spans)

    formatted = formatted_logs(records)
    assert canary_question not in formatted
    assert sample_results[0].chunk.text not in formatted
    entries = json_logs(records)
    api_log = next(item for item in entries if item["message"] == "api.request.completed")
    assert api_log["request_id"] == "obs-api-trace-1"
    assert api_log["trace_id"] == f"{trace_id:032x}"
    assert api_log["http_route"] == "/api/v1/questions"
    assert api_log["status_code"] == 200
    query_log = next(item for item in entries if item["message"] == "query.completed")
    assert query_log["request_id"] == "obs-api-trace-1"
    assert query_log["trace_id"] == f"{trace_id:032x}"
    assert query_log["outcome"] == "answered"


def test_server_spans_sanitize_exception_text_and_query_strings() -> None:
    app = create_app(Settings(_env_file=None, app_env="test"))

    @app.get("/trace-probe")
    async def trace_probe() -> dict[str, bool]:
        raise RuntimeError("CANARY-TRACE-EXCEPTION")

    reset_spans()
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/trace-probe?q=CANARY-QUERY-TEXT",
            headers={"X-Request-ID": "trace-sanitize-1"},
        )

    assert response.status_code == 500
    spans = finished_spans()
    assert spans
    serialized = repr(
        [
            (
                span.name,
                dict(span.attributes or {}),
                span.status.description,
                [(event.name, dict(event.attributes or {})) for event in span.events],
            )
            for span in spans
        ]
    )
    assert "CANARY" not in serialized
    for span in spans:
        attributes = dict(span.attributes or {})
        for key, value in attributes.items():
            assert not key.lower().endswith(".query")
            if key.lower() in {"http.url", "url.full"}:
                assert "?" not in str(value)


def test_unhandled_error_log_keeps_request_id() -> None:
    app = create_app(Settings(_env_file=None, app_env="test"))

    @app.get("/boom-log")
    async def boom_log() -> dict[str, bool]:
        raise RuntimeError("boom")

    with (
        TestClient(app, raise_server_exceptions=False) as client,
        capture_logs() as records,
    ):
        response = client.get("/boom-log", headers={"X-Request-ID": "boom-log-1"})

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "boom-log-1"
    assert response.json()["error"]["request_id"] == "boom-log-1"
    entries = json_logs(records)
    unhandled = next(item for item in entries if item["message"] == "unhandled_error")
    assert unhandled["request_id"] == "boom-log-1"
    assert unhandled["event"] == "unhandled_error"
    assert unhandled["error_code"] == "internal_error"
    assert unhandled["status_code"] == 500


def test_direct_rag_call_generates_correlation_id(
    sample_results: tuple[SearchResult, ...],
) -> None:
    service = build_service(
        search_provider=MockSearchProvider(sample_results),
        repository=setup_repository(sample_results),
        llm_provider=MockLLMProvider(),
    )
    token = request_id_context.set("-")
    try:
        with capture_logs() as records:
            outcome = asyncio.run(
                service.answer_question("What should be inspected?", default_user())
            )
    finally:
        request_id_context.reset(token)

    entries = json_logs(records)
    generated = {item["request_id"] for item in entries if item["logger"] == "aksara.generation"}
    assert generated
    assert "-" not in generated
    assert len(generated) == 1
    assert outcome.usage.request_id == next(iter(generated))
    messages = {item["message"] for item in entries if item["logger"] == "aksara.generation"}
    assert {"retrieval.completed", "llm.completed", "query.completed"} <= messages


def test_retrieval_orchestrator_emits_metrics_logs_and_span(
    sample_results: tuple[SearchResult, ...],
) -> None:
    config = RetrievalConfig(
        business_timezone="UTC",
        thai_tokenizer_engine="newmm",
        embedding_dimensions=8,
        search_candidate_limit=5,
        search_rerank_min_score=2.0,
        retrieval_result_limit=5,
        search_timeout_seconds=1.0,
        search_max_retries=0,
        embedding_timeout_seconds=1.0,
        embedding_max_retries=0,
    )
    orchestrator = RetrievalOrchestrator(
        search_provider=MockSearchProvider(sample_results),
        config=config,
        clock=lambda: FIXED_NOW,
    )
    canary = "CANARY-RETRIEVAL-QUERY text"
    before_duration_count, _ = histogram_totals("aksara.retrieval.duration", {"outcome": "ok"})
    before_results_count, _ = histogram_totals("aksara.retrieval.results", {"outcome": "ok"})
    reset_spans()

    with capture_logs() as records:
        results = asyncio.run(orchestrator.search(canary, default_user()))

    assert len(results) > 0
    formatted = formatted_logs(records)
    assert canary not in formatted
    entries = json_logs(records)
    completed = next(item for item in entries if item["message"] == "retrieval.completed")
    assert completed["result_count"] == len(results)
    assert completed["outcome"] == "ok"
    assert completed["duration_ms"] >= 0
    assert completed["request_id"] != "-"
    spans = finished_spans()
    retrieval_span = _span_by_name(spans, "retrieval.query")
    assert retrieval_span.attributes["retrieval.result_count"] == len(results)
    assert retrieval_span.attributes["request.id"] == completed["request_id"]
    _assert_no_canary_in_spans(spans)
    duration_count, _ = histogram_totals("aksara.retrieval.duration", {"outcome": "ok"})
    results_count, _ = histogram_totals("aksara.retrieval.results", {"outcome": "ok"})
    assert duration_count - before_duration_count == 1
    assert results_count - before_results_count == 1


def test_azure_search_query_emits_embedding_and_search_spans_without_query_text() -> None:
    config = RetrievalConfig(
        business_timezone="UTC",
        thai_tokenizer_engine="newmm",
        embedding_dimensions=8,
        search_candidate_limit=5,
        search_rerank_min_score=2.0,
        retrieval_result_limit=5,
        search_timeout_seconds=1.0,
        search_max_retries=0,
        embedding_timeout_seconds=1.0,
        embedding_max_retries=0,
    )
    tokenizer = ThaiLexicalProcessor(engine="newmm")
    identity = IndexIdentity(
        embedding_model_id="fake-embedding-v1",
        embedding_dimensions=8,
        tokenizer_config_version=tokenizer.tokenizer_config_version,
    )
    index = build_index_schema(config=config, identity=identity)
    text = "CANARY-SEARCH-DOCUMENT-TEXT"
    metadata = make_metadata()
    chunk = make_chunk(
        chunk_id="chunk-obs",
        document_id="doc-obs",
        version_id="ver-obs",
        version=1,
        text=text,
        end_offset=len(text),
        start_offset=0,
    )
    indexed = make_indexed_chunk(
        chunk,
        metadata,
        [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8],
    )
    document = map_indexed_chunk(indexed, lexical_processor=tokenizer)
    fake_search = FakeSearchClient(
        search_handler=lambda _: [FakeSearchHit(document, score=3.0, reranker_score=3.0)]
    )
    provider = AzureSearchProvider(
        embedding_provider=MockEmbeddingProvider(
            dimension=8,
            model_id="fake-embedding-v1",
        ),
        search_client=cast(SearchClient, fake_search),
        index_client=cast(SearchIndexClient, FakeIndexClient(index=index)),
        config=config,
        clock=lambda: FIXED_NOW,
    )
    query_text = "CANARY-SEARCH-QUERY text"
    search_query = SearchQuery(
        query=query_text,
        user_context=make_user_context(roles=("employee",), department="operations"),
        limit=5,
    )
    before_embedding, _ = histogram_totals(
        "aksara.embedding.duration",
        {"model_id": "fake-embedding-v1", "outcome": "success"},
    )
    reset_spans()
    tracer = trace.get_tracer("aksara.test")
    with capture_logs() as records, tracer.start_as_current_span("test.retrieval.root"):
        results = asyncio.run(provider.search(search_query))

    assert len(results) == 1
    formatted = formatted_logs(records)
    assert query_text not in formatted
    assert text not in formatted
    entries = json_logs(records)
    embedding_log = next(
        item for item in entries if item["message"] == "retrieval.embedding.completed"
    )
    assert embedding_log["model_id"] == "fake-embedding-v1"
    assert embedding_log["outcome"] == "success"
    search_log = next(item for item in entries if item["message"] == "retrieval.search.completed")
    assert search_log["candidate_count"] == 1
    assert search_log["result_count"] == 1
    assert search_log["outcome"] == "ok"
    assert search_log["duration_ms"] >= 0
    spans = finished_spans()
    root_span = _span_by_name(spans, "test.retrieval.root")
    embed_span = _span_by_name(spans, "retrieval.embedding")
    search_span = _span_by_name(spans, "retrieval.search")
    assert embed_span.context.trace_id == root_span.context.trace_id
    assert search_span.context.trace_id == root_span.context.trace_id
    assert embed_span.parent is not None
    assert embed_span.parent.span_id == root_span.context.span_id
    assert search_span.parent is not None
    assert search_span.parent.span_id == root_span.context.span_id
    _assert_no_canary_in_spans(spans)
    after_embedding, _ = histogram_totals(
        "aksara.embedding.duration",
        {"model_id": "fake-embedding-v1", "outcome": "success"},
    )
    assert after_embedding - before_embedding == 1
