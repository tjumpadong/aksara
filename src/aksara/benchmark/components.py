"""In-process component benchmarks and stage-level profiling."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from aksara.benchmark.dataset import BenchmarkDataset, BenchmarkDocument
from aksara.benchmark.metrics import LatencyDistribution, scenario_metrics
from aksara.benchmark.resources import sample_process_resources
from aksara.benchmark.support import (
    BENCH_EMBEDDING_DIMENSIONS,
    BENCH_EMBEDDING_MODEL_ID,
    BENCH_USER_CONTEXT,
    FIXED_NOW,
    FIXED_TODAY,
    BenchmarkDocumentRepository,
    BenchmarkEmbeddingProvider,
    BenchmarkStack,
    build_ingestion_settings,
    build_search_provider,
    create_stack,
    prepare_stored_version,
)
from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    SearchResult,
    VersionFailure,
)
from aksara.generation.service import RagService
from aksara.generation.usage import RagOutcome
from aksara.ingestion.chunker import DeterministicTextChunker
from aksara.ingestion.embeddings import EmbeddingBatcher
from aksara.ingestion.intake import build_stored_document, validate_submission
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionPipeline
from aksara.interfaces.chunker import ChunkingRequest, TextChunker
from aksara.interfaces.embeddings import EmbeddingProvider, EmbeddingResult
from aksara.interfaces.parser import DocumentParser, ParsedDocument, ParseRequest
from aksara.interfaces.repository import DocumentRepository
from aksara.interfaces.search import IndexedChunk, SearchProvider, SearchQuery
from aksara.retrieval.diagnostics import SearchDiagnostics
from aksara.retrieval.orchestrator import RetrievalOrchestrator


@dataclass
class JobStageRecorder:
    """Collect per-job stage durations and operation counts."""

    durations: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)

    def reset(self) -> None:
        self.durations.clear()
        self.counts.clear()

    def add_duration(self, stage: str, seconds: float) -> None:
        self.durations[stage] = self.durations.get(stage, 0.0) + seconds

    def add_count(self, name: str) -> None:
        self.counts[name] = self.counts.get(name, 0) + 1


class TimedParser:
    """Wrap a parser to record parse duration."""

    def __init__(self, inner: DocumentParser, recorder: JobStageRecorder) -> None:
        self._inner = inner
        self._recorder = recorder

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        started = time.perf_counter()
        result = await self._inner.parse(request)
        self._recorder.add_duration("parse", time.perf_counter() - started)
        return result


class TimedChunker:
    """Wrap a chunker to record chunk duration."""

    def __init__(self, inner: TextChunker, recorder: JobStageRecorder) -> None:
        self._inner = inner
        self._recorder = recorder

    def chunk(self, request: ChunkingRequest) -> list[DocumentChunk]:
        started = time.perf_counter()
        result = self._inner.chunk(request)
        self._recorder.add_duration("chunk", time.perf_counter() - started)
        return result


class TimedEmbeddingProvider:
    """Wrap an embedding provider to record provider call duration."""

    def __init__(self, inner: EmbeddingProvider, recorder: JobStageRecorder) -> None:
        self._inner = inner
        self._recorder = recorder

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        started = time.perf_counter()
        result = await self._inner.embed(texts)
        self._recorder.add_duration("embedding_provider", time.perf_counter() - started)
        return result


class TimedSearchProvider:
    """Wrap a search provider to record index and search durations."""

    def __init__(self, inner: SearchProvider, recorder: JobStageRecorder) -> None:
        self._inner = inner
        self._recorder = recorder

    async def index_chunks(self, chunks: Sequence[IndexedChunk]) -> None:
        started = time.perf_counter()
        await self._inner.index_chunks(chunks)
        self._recorder.add_duration("search_index", time.perf_counter() - started)

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        started = time.perf_counter()
        result = await self._inner.search(query)
        self._recorder.add_duration("search_provider", time.perf_counter() - started)
        return result


class TimedRepository:
    """Wrap a document repository to record operation durations and counts."""

    def __init__(self, inner: DocumentRepository, recorder: JobStageRecorder) -> None:
        self._inner = inner
        self._recorder = recorder

    async def create_document(self, document: Document, version: DocumentVersion) -> None:
        started = time.perf_counter()
        await self._inner.create_document(document, version)
        self._finish("create_document", started)

    async def get_document(self, document_id: str) -> Document | None:
        started = time.perf_counter()
        result = await self._inner.get_document(document_id)
        self._finish("get_document", started)
        return result

    async def create_version(self, version: DocumentVersion) -> None:
        started = time.perf_counter()
        await self._inner.create_version(version)
        self._finish("create_version", started)

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        started = time.perf_counter()
        result = await self._inner.get_version(version_id)
        self._finish("get_version", started)
        return result

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        started = time.perf_counter()
        result = await self._inner.get_latest_version(document_id)
        self._finish("get_latest_version", started)
        return result

    async def update_version_status(
        self,
        version_id: str,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> None:
        started = time.perf_counter()
        await self._inner.update_version_status(
            version_id,
            status,
            indexed_at=indexed_at,
            failure=failure,
        )
        self._finish("update_version_status", started)

    def _finish(self, name: str, started: float) -> None:
        self._recorder.add_duration("repository", time.perf_counter() - started)
        self._recorder.add_count(name)


def _stage_summary(samples: dict[str, list[float]]) -> dict[str, dict[str, float | int]]:
    return {
        stage: LatencyDistribution.from_latencies(values).to_dict()
        for stage, values in samples.items()
        if values
    }


def _resource_summary(cpu_started: float) -> dict[str, float | int | None]:
    after = sample_process_resources()
    return {
        "process_cpu_seconds": round(max(0.0, time.process_time() - cpu_started), 6),
        "rss_kb": after.rss_kb,
        "peak_rss_kb": after.peak_rss_kb,
    }


def _average_counts(samples: dict[str, list[float]]) -> dict[str, float]:
    return {
        name: round(sum(values) / len(values), 3) if values else 0.0
        for name, values in sorted(samples.items())
    }


async def _chunk_dataset(
    dataset: BenchmarkDataset,
    *,
    embedding_dimensions: int,
) -> dict[str, list[DocumentChunk]]:
    parser = PlainTextDocumentParser()
    chunker = DeterministicTextChunker()
    settings = build_ingestion_settings(embedding_dimensions)
    chunks_by_document: dict[str, list[DocumentChunk]] = {}
    for document in dataset.documents:
        parsed = await parser.parse(
            ParseRequest(
                content=document.content,
                format=DocumentFormat.TEXT,
                filename=document.filename,
            )
        )
        chunks_by_document[document.document_id] = chunker.chunk(
            ChunkingRequest(
                document_id=document.document_id,
                version_id=f"{document.document_id}-v1",
                version=1,
                parsed=parsed,
                declared_language=document.metadata.language,
                pipeline_version=settings.pipeline_version,
                max_tokens=settings.chunk_max_tokens,
                overlap_tokens=settings.chunk_overlap_tokens,
            )
        )
    return chunks_by_document


async def run_upload_intake(
    dataset: BenchmarkDataset,
    *,
    cycles: int,
    warmup_cycles: int,
) -> dict[str, Any]:
    """Measure upload validation, stored-record construction, and repository create."""

    repository = BenchmarkDocumentRepository()
    counter = 0

    async def one_upload(document: BenchmarkDocument) -> None:
        nonlocal counter
        counter += 1
        upload = validate_submission(
            metadata=document.metadata,
            filename=document.filename,
            media_type=document.media_type,
            content=document.content,
        )
        stored_document, version = build_stored_document(
            upload,
            document_id=f"doc-upload-{counter:06d}",
            version_id=f"ver-upload-{counter:06d}",
            created_at=FIXED_NOW,
        )
        await repository.create_document(stored_document, version)

    for _ in range(warmup_cycles):
        for document in dataset.documents:
            await one_upload(document)

    latencies_ms: list[float] = []
    error_types: Counter[str] = Counter()
    cpu_started = time.process_time()
    started = time.perf_counter()
    for _ in range(cycles):
        for document in dataset.documents:
            op_started = time.perf_counter()
            try:
                await one_upload(document)
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            latencies_ms.append((time.perf_counter() - op_started) * 1000.0)
    elapsed = time.perf_counter() - started
    return {
        "category": "component",
        "description": (
            "Production upload intake path: validate_submission, build_stored_document, "
            "and in-memory repository create. No production HTTP upload route exists."
        ),
        "workload": {
            "documents": len(dataset.documents),
            "cycles": cycles,
            "iterations": cycles * len(dataset.documents),
            "warmup_cycles": warmup_cycles,
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=elapsed,
        ),
        "resources": _resource_summary(cpu_started),
        "extra": {
            "total_upload_bytes": dataset.total_document_bytes * cycles,
            "avg_document_bytes": round(dataset.total_document_bytes / len(dataset.documents), 1),
            "error_types": dict(error_types),
        },
    }


async def run_embedding_generation(
    dataset: BenchmarkDataset,
    *,
    cycles: int,
    warmup_cycles: int,
    embedding_dimensions: int = BENCH_EMBEDDING_DIMENSIONS,
) -> dict[str, Any]:
    """Measure production embedding batching and validation with a mock provider."""

    chunks_by_document = await _chunk_dataset(dataset, embedding_dimensions=embedding_dimensions)
    total_chunks = sum(len(chunks) for chunks in chunks_by_document.values())
    provider = BenchmarkEmbeddingProvider(dimensions=embedding_dimensions)
    batcher = EmbeddingBatcher(
        provider,
        model_id=BENCH_EMBEDDING_MODEL_ID,
        dimensions=embedding_dimensions,
        batch_size=32,
    )

    async def one_document(document: BenchmarkDocument) -> tuple[float, float]:
        mock_before = provider.mock_compute_seconds
        started = time.perf_counter()
        vectors = await batcher.embed_chunks(chunks_by_document[document.document_id])
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        mock_ms = (provider.mock_compute_seconds - mock_before) * 1000.0
        if len(vectors) != len(chunks_by_document[document.document_id]):
            raise RuntimeError("embedding provider returned an unexpected vector count")
        return elapsed_ms, mock_ms

    for _ in range(warmup_cycles):
        for document in dataset.documents:
            await one_document(document)

    latencies_ms: list[float] = []
    mock_provider_ms: list[float] = []
    error_types: Counter[str] = Counter()
    requests_before = provider.requests
    cpu_started = time.process_time()
    started = time.perf_counter()
    for _ in range(cycles):
        for document in dataset.documents:
            try:
                elapsed_ms, mock_ms = await one_document(document)
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            latencies_ms.append(elapsed_ms)
            mock_provider_ms.append(mock_ms)
    elapsed = time.perf_counter() - started
    mock_avg = sum(mock_provider_ms) / len(mock_provider_ms) if mock_provider_ms else 0.0
    latency_avg = sum(latencies_ms) / len(latencies_ms) if latencies_ms else 0.0
    chunks_embedded = total_chunks * cycles
    return {
        "category": "component",
        "description": (
            "Production EmbeddingBatcher batching and validation over synthetic document "
            "chunks with a deterministic mock embedding provider (no network call)."
        ),
        "workload": {
            "documents": len(dataset.documents),
            "cycles": cycles,
            "iterations": cycles * len(dataset.documents),
            "warmup_cycles": warmup_cycles,
            "chunks_per_document_pass": total_chunks,
            "embedding_dimensions": embedding_dimensions,
            "batch_size": 32,
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=elapsed,
        ),
        "resources": _resource_summary(cpu_started),
        "extra": {
            "mock_provider_avg_ms": round(mock_avg, 3),
            "batcher_overhead_avg_ms": round(max(0.0, latency_avg - mock_avg), 3),
            "mock_provider_calls": provider.requests - requests_before,
            "total_chunks_embedded": chunks_embedded,
            "chunks_per_second": round(chunks_embedded / elapsed, 3) if elapsed > 0 else 0.0,
            "error_types": dict(error_types),
        },
    }


async def run_ingestion(
    dataset: BenchmarkDataset,
    *,
    cycles: int,
    warmup_cycles: int,
    embedding_dimensions: int = BENCH_EMBEDDING_DIMENSIONS,
) -> dict[str, Any]:
    """Measure the production ingestion pipeline with deterministic mock providers."""

    stack = await create_stack(
        dataset,
        embedding_dimensions=embedding_dimensions,
        retain_index_documents=False,
        seed=False,
    )
    pipeline = IngestionPipeline(
        parser=PlainTextDocumentParser(),
        embedding_provider=stack.embedding,
        repository=stack.repository,
        search_provider=stack.search,
        settings=build_ingestion_settings(embedding_dimensions),
        clock=lambda: FIXED_NOW,
    )
    counter = 0

    async def one_ingestion(document: BenchmarkDocument) -> int:
        nonlocal counter
        counter += 1
        version_id = f"ver-ingest-{counter:06d}"
        prepared_document = replace(document, document_id=f"doc-ingest-{counter:06d}")
        prepared = await prepare_stored_version(stack.repository, prepared_document, version_id)
        outcome = await pipeline.process(prepared.version_id, document.content)
        if outcome.status is not DocumentStatus.ACTIVE:
            raise RuntimeError(f"unexpected ingestion status {outcome.status.value}")
        return outcome.chunks_indexed

    for _ in range(warmup_cycles):
        for document in dataset.documents:
            await one_ingestion(document)

    latencies_ms: list[float] = []
    error_types: Counter[str] = Counter()
    chunks_total = 0
    cpu_started = time.process_time()
    started = time.perf_counter()
    for _ in range(cycles):
        for document in dataset.documents:
            op_started = time.perf_counter()
            try:
                chunks_total += await one_ingestion(document)
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            latencies_ms.append((time.perf_counter() - op_started) * 1000.0)
    elapsed = time.perf_counter() - started
    completed = len(latencies_ms)
    return {
        "category": "component",
        "description": (
            "Production IngestionPipeline.process from a stored version through parse, "
            "chunk, mock embedding, search index mapping, and lifecycle status updates."
        ),
        "workload": {
            "documents": len(dataset.documents),
            "cycles": cycles,
            "iterations": cycles * len(dataset.documents),
            "warmup_cycles": warmup_cycles,
            "embedding_dimensions": embedding_dimensions,
            "chunk_max_tokens": 500,
            "embedding_batch_size": 32,
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=elapsed,
        ),
        "resources": _resource_summary(cpu_started),
        "extra": {
            "chunks_indexed_total": chunks_total,
            "avg_chunks_per_document": round(chunks_total / completed, 3) if completed else 0.0,
            "chunks_per_second": round(chunks_total / elapsed, 3) if elapsed > 0 else 0.0,
            "error_types": dict(error_types),
        },
    }


async def run_ingestion_stage_profile(
    dataset: BenchmarkDataset,
    *,
    cycles: int,
    embedding_dimensions: int = BENCH_EMBEDDING_DIMENSIONS,
) -> dict[str, Any]:
    """Break ingestion latency into parser, chunker, embedding, index, and repository stages."""

    stack = await create_stack(
        dataset,
        embedding_dimensions=embedding_dimensions,
        retain_index_documents=False,
        seed=False,
    )
    recorder = JobStageRecorder()
    pipeline = IngestionPipeline(
        parser=TimedParser(PlainTextDocumentParser(), recorder),
        chunker=TimedChunker(DeterministicTextChunker(), recorder),
        embedding_provider=TimedEmbeddingProvider(stack.embedding, recorder),
        repository=TimedRepository(stack.repository, recorder),
        search_provider=TimedSearchProvider(stack.search, recorder),
        settings=build_ingestion_settings(embedding_dimensions),
        clock=lambda: FIXED_NOW,
    )
    stage_samples: dict[str, list[float]] = {}
    latencies_ms: list[float] = []
    operation_counts: Counter[str] = Counter()
    index_identity_calls = 0
    chunks_total = 0
    counter = 0
    error_types: Counter[str] = Counter()

    for _ in range(cycles):
        for document in dataset.documents:
            counter += 1
            version_id = f"ver-stage-{counter:06d}"
            prepared_document = replace(document, document_id=f"doc-stage-{counter:06d}")
            prepared = await prepare_stored_version(stack.repository, prepared_document, version_id)
            recorder.reset()
            index_calls_before = stack.index_client.get_index_call_count
            started = time.perf_counter()
            try:
                outcome = await pipeline.process(prepared.version_id, document.content)
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            total_ms = (time.perf_counter() - started) * 1000.0
            if outcome.status is not DocumentStatus.ACTIVE:
                error_types["UnexpectedStatus"] += 1
                continue
            chunks_total += outcome.chunks_indexed
            latencies_ms.append(total_ms)
            stage_ms = {stage: seconds * 1000.0 for stage, seconds in recorder.durations.items()}
            stage_ms["other"] = max(0.0, total_ms - sum(stage_ms.values()))
            for stage, value in stage_ms.items():
                stage_samples.setdefault(stage, []).append(value)
            operation_counts.update(recorder.counts)
            index_identity_calls += stack.index_client.get_index_call_count - index_calls_before

    completed = len(latencies_ms)
    return {
        "category": "stage_profile",
        "description": (
            "Sequential ingestion stage breakdown using timing wrappers around production "
            "components and mock providers."
        ),
        "workload": {
            "documents": len(dataset.documents),
            "cycles": cycles,
            "iterations": cycles * len(dataset.documents),
            "embedding_dimensions": embedding_dimensions,
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=sum(latencies_ms) / 1000.0,
        ),
        "stages": _stage_summary(stage_samples),
        "extra": {
            "chunks_indexed_total": chunks_total,
            "repository_operations_total": dict(operation_counts),
            "repository_operations_per_job": {
                name: round(count / completed, 3) if completed else 0.0
                for name, count in sorted(operation_counts.items())
            },
            "index_identity_calls_total": index_identity_calls,
            "index_identity_calls_per_job": round(index_identity_calls / completed, 3)
            if completed
            else 0.0,
            "error_types": dict(error_types),
        },
    }


async def run_retrieval(
    dataset: BenchmarkDataset,
    stack: BenchmarkStack,
    *,
    cycles: int,
    warmup_cycles: int,
) -> dict[str, Any]:
    """Measure RetrievalOrchestrator latency with production search adapter and mock SDK."""

    orchestrator = RetrievalOrchestrator(
        search_provider=stack.search,
        config=stack.retrieval_config,
        repository=stack.repository,
        clock=lambda: FIXED_NOW,
    )

    async def one_query(query_text: str) -> int:
        results = await orchestrator.search(
            query_text,
            BENCH_USER_CONTEXT,
            limit=stack.retrieval_config.retrieval_result_limit,
        )
        return len(results)

    for _ in range(warmup_cycles):
        for query in dataset.queries:
            await one_query(query.text)

    latencies_ms: list[float] = []
    result_counts: list[int] = []
    empty_results = 0
    error_types: Counter[str] = Counter()
    cpu_started = time.process_time()
    started = time.perf_counter()
    for _ in range(cycles):
        for query in dataset.queries:
            op_started = time.perf_counter()
            try:
                count = await one_query(query.text)
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            latencies_ms.append((time.perf_counter() - op_started) * 1000.0)
            result_counts.append(count)
            if count == 0:
                empty_results += 1
    elapsed = time.perf_counter() - started
    return {
        "category": "component",
        "description": (
            "Production RetrievalOrchestrator and AzureSearchProvider adapter with mock "
            "search SDK client, mock query embedding, and in-memory repository."
        ),
        "workload": {
            "queries": len(dataset.queries),
            "cycles": cycles,
            "iterations": cycles * len(dataset.queries),
            "warmup_cycles": warmup_cycles,
            "candidate_limit": stack.retrieval_config.search_candidate_limit,
            "result_limit": stack.retrieval_config.retrieval_result_limit,
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=elapsed,
        ),
        "resources": _resource_summary(cpu_started),
        "extra": {
            "avg_result_count": round(sum(result_counts) / len(result_counts), 3)
            if result_counts
            else 0.0,
            "empty_result_rate": round(empty_results / len(result_counts), 6)
            if result_counts
            else 0.0,
            "indexed_chunks": len(stack.search_client.uploaded_documents),
            "error_types": dict(error_types),
        },
    }


async def run_retrieval_stage_profile(
    dataset: BenchmarkDataset,
    stack: BenchmarkStack,
    *,
    cycles: int,
) -> dict[str, Any]:
    """Break retrieval latency into adapter stages and repository verification."""

    diagnostics: list[SearchDiagnostics] = []
    provider = build_search_provider(stack, diagnostics_sink=diagnostics.append)
    recorder = JobStageRecorder()
    orchestrator = RetrievalOrchestrator(
        search_provider=provider,
        config=stack.retrieval_config,
        repository=TimedRepository(stack.repository, recorder),
        clock=lambda: FIXED_NOW,
    )
    stage_samples: dict[str, list[float]] = {}
    latencies_ms: list[float] = []
    count_samples: dict[str, list[float]] = {}
    result_counts: list[int] = []
    error_types: Counter[str] = Counter()

    for _ in range(cycles):
        for query in dataset.queries:
            diagnostics.clear()
            recorder.reset()
            index_calls_before = stack.index_client.get_index_call_count
            search_calls_before = stack.search_client.search_call_count
            embedding_requests_before = stack.embedding.requests
            started = time.perf_counter()
            try:
                results = await orchestrator.search(
                    query.text,
                    BENCH_USER_CONTEXT,
                    limit=stack.retrieval_config.retrieval_result_limit,
                )
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            total_ms = (time.perf_counter() - started) * 1000.0
            latencies_ms.append(total_ms)
            result_counts.append(len(results))
            internal = diagnostics[-1].stage_timings_ms if diagnostics else {}
            for stage in ("normalize", "index_identity", "embedding", "search", "ranking"):
                stage_samples.setdefault(stage, []).append(float(internal.get(stage, 0.0)))
            repository_ms = recorder.durations.get("repository", 0.0) * 1000.0
            stage_samples.setdefault("repository", []).append(repository_ms)
            internal_total = sum(float(value) for value in internal.values())
            stage_samples.setdefault("other", []).append(
                max(0.0, total_ms - internal_total - repository_ms)
            )
            count_samples.setdefault("repository_get_version", []).append(
                float(recorder.counts.get("get_version", 0))
            )
            count_samples.setdefault("index_identity_calls", []).append(
                float(stack.index_client.get_index_call_count - index_calls_before)
            )
            count_samples.setdefault("search_calls", []).append(
                float(stack.search_client.search_call_count - search_calls_before)
            )
            count_samples.setdefault("embedding_requests", []).append(
                float(stack.embedding.requests - embedding_requests_before)
            )

    return {
        "category": "stage_profile",
        "description": (
            "Retrieval stage breakdown from production diagnostics plus repository "
            "re-verification timing. Mock search SDK and mock query embedding."
        ),
        "workload": {
            "queries": len(dataset.queries),
            "cycles": cycles,
            "iterations": cycles * len(dataset.queries),
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=sum(latencies_ms) / 1000.0,
        ),
        "stages": _stage_summary(stage_samples),
        "extra": {
            "avg_counts_per_query": _average_counts(count_samples),
            "avg_result_count": round(sum(result_counts) / len(result_counts), 3)
            if result_counts
            else 0.0,
            "error_types": dict(error_types),
        },
    }


def _install_span_exporter() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    else:
        sdk_provider = TracerProvider()
        sdk_provider.add_span_processor(SimpleSpanProcessor(exporter))
        trace.set_tracer_provider(sdk_provider)
    return exporter


async def run_qa_stage_profile(
    dataset: BenchmarkDataset,
    stack: BenchmarkStack,
    *,
    cycles: int,
    warmup_cycles: int,
) -> dict[str, Any]:
    """Measure the complete in-process question-answering service with span breakdown."""

    exporter = _install_span_exporter()
    recorder = JobStageRecorder()
    timed_repository = TimedRepository(stack.repository, recorder)
    service = RagService(
        search_provider=stack.search,
        repository=timed_repository,
        llm_provider=stack.llm,
        config=stack.rag_config,
        today_provider=lambda: FIXED_TODAY,
    )

    async def one_question(query_text: str, request_id: str) -> RagOutcome:
        return await service.answer_question(
            query_text,
            BENCH_USER_CONTEXT,
            request_id=request_id,
        )

    for index in range(warmup_cycles):
        for query in dataset.queries:
            await one_question(query.text, f"warmup-{index}")

    latencies_ms: list[float] = []
    stage_samples: dict[str, list[float]] = {}
    count_samples: dict[str, list[float]] = {}
    error_types: Counter[str] = Counter()
    dispositions: Counter[str] = Counter()
    citations: list[int] = []
    passages: list[int] = []
    question_index = 0
    span_names = (
        "rag.retrieval",
        "rag.post_retrieval_check",
        "rag.context_assembly",
        "rag.generation",
        "rag.citation_validation",
    )
    for _ in range(cycles):
        for query in dataset.queries:
            question_index += 1
            exporter.clear()
            recorder.reset()
            index_calls_before = stack.index_client.get_index_call_count
            search_calls_before = stack.search_client.search_call_count
            embedding_requests_before = stack.embedding.requests
            llm_requests_before = stack.llm.requests
            started = time.perf_counter()
            try:
                outcome = await one_question(query.text, f"bench-{question_index:05d}")
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            total_ms = (time.perf_counter() - started) * 1000.0
            latencies_ms.append(total_ms)
            dispositions[outcome.answer.disposition.value] += 1
            citations.append(len(outcome.answer.citations))
            passages.append(outcome.usage.passage_count)
            spans = {span.name: span for span in exporter.get_finished_spans()}
            query_stage_total = 0.0
            for name in span_names:
                span = spans.get(name)
                if span is None or span.start_time is None or span.end_time is None:
                    continue
                duration_ms = (span.end_time - span.start_time) / 1_000_000.0
                stage_samples.setdefault(name, []).append(duration_ms)
                query_stage_total += duration_ms
            stage_samples.setdefault("other", []).append(max(0.0, total_ms - query_stage_total))
            count_samples.setdefault("repository_get_version", []).append(
                float(recorder.counts.get("get_version", 0))
            )
            count_samples.setdefault("repository_get_latest_version", []).append(
                float(recorder.counts.get("get_latest_version", 0))
            )
            count_samples.setdefault("repository_operations_total", []).append(
                float(sum(recorder.counts.values()))
            )
            count_samples.setdefault("index_identity_calls", []).append(
                float(stack.index_client.get_index_call_count - index_calls_before)
            )
            count_samples.setdefault("search_calls", []).append(
                float(stack.search_client.search_call_count - search_calls_before)
            )
            count_samples.setdefault("embedding_requests", []).append(
                float(stack.embedding.requests - embedding_requests_before)
            )
            count_samples.setdefault("llm_requests", []).append(
                float(stack.llm.requests - llm_requests_before)
            )

    return {
        "category": "stage_profile",
        "description": (
            "In-process RagService.answer_question breakdown from OpenTelemetry spans "
            "with mock search, embedding, repository, and LLM providers."
        ),
        "workload": {
            "queries": len(dataset.queries),
            "cycles": cycles,
            "iterations": cycles * len(dataset.queries),
            "warmup_cycles": warmup_cycles,
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=sum(latencies_ms) / 1000.0,
        ),
        "stages": _stage_summary(stage_samples),
        "extra": {
            "avg_counts_per_query": _average_counts(count_samples),
            "dispositions": dict(dispositions),
            "avg_citations": round(sum(citations) / len(citations), 3) if citations else 0.0,
            "avg_passages": round(sum(passages) / len(passages), 3) if passages else 0.0,
            "error_types": dict(error_types),
        },
    }
