import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.errors import (
    DocumentParsingError,
    DocumentRepositoryError,
    EmbeddingProviderError,
    SearchProviderError,
)
from aksara.domain.models import (
    Document,
    DocumentMetadata,
    DocumentVersion,
    SearchResult,
    VersionFailure,
)
from aksara.ingestion.chunker import DeterministicTextChunker
from aksara.ingestion.errors import InvalidStatusTransitionError
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionOutcome, IngestionPipeline, IngestionSettings
from aksara.interfaces.chunker import ChunkingRequest
from aksara.interfaces.embeddings import EmbeddingResult
from aksara.interfaces.parser import ParsedDocument, ParseRequest
from aksara.interfaces.search import IndexedChunk, SearchQuery
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.repository import MockDocumentRepository
from tests.support.builders import (
    make_document_for_version,
    make_document_version,
    make_metadata,
)

FIXED_NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
BASE_CONTENT = (
    b"1 Purpose\n\n"
    b"This policy defines how employees claim reimbursable expenses.\n\n"
    b"2 Scope\n\n"
    b"It applies to all employees.\n"
)
BASE_SETTINGS = IngestionSettings(
    embedding_model_id="fake-embedding-v1",
    embedding_dimensions=4,
    embedding_batch_size=2,
    chunk_max_tokens=200,
    max_attempts=2,
    retry_base_seconds=1.0,
    retry_max_seconds=4.0,
    retry_jitter_ratio=0.0,
)


def _clock() -> datetime:
    return FIXED_NOW


def _sleep_recorder(delays: list[float]) -> Callable[[float], Awaitable[None]]:
    async def sleep(seconds: float) -> None:
        delays.append(seconds)

    return sleep


def _seed_version(
    version: DocumentVersion,
) -> MockDocumentRepository:
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    return repository


def _version(
    *,
    content: bytes = BASE_CONTENT,
    status: DocumentStatus = DocumentStatus.STORED,
    metadata: DocumentMetadata | None = None,
    version_id: str = "ver-pipeline-001",
    document_id: str = "doc-pipeline-001",
    indexed_at: datetime | None = None,
    failure: VersionFailure | None = None,
) -> DocumentVersion:
    return make_document_version(
        version_id=version_id,
        document_id=document_id,
        version=1,
        status=status,
        metadata=metadata or make_metadata(),
        content=content,
        created_at=FIXED_NOW,
        indexed_at=indexed_at,
        failure=failure,
    )


class RecordingSearchProvider:
    def __init__(
        self,
        *,
        failure_count: int = 0,
        partial_failure_count: int = 0,
    ) -> None:
        self.failure_count = failure_count
        self.partial_failure_count = partial_failure_count
        self.calls: list[list[str]] = []
        self.indexed: dict[str, IndexedChunk] = {}

    async def index_chunks(self, chunks: Sequence[IndexedChunk]) -> None:
        items = list(chunks)
        self.calls.append([item.chunk.chunk_id for item in items])
        if self.partial_failure_count > 0:
            self.partial_failure_count -= 1
            for item in items[: max(1, len(items) // 2)]:
                self.indexed[item.chunk.chunk_id] = item
            raise SearchProviderError("search indexing timeout")
        if self.failure_count > 0:
            self.failure_count -= 1
            raise SearchProviderError("search indexing timeout")
        for item in items:
            self.indexed[item.chunk.chunk_id] = item

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        return []


class FlakyParser:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0
        self._delegate = PlainTextDocumentParser()

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        self.calls += 1
        if self.calls <= self.failures:
            raise DocumentParsingError("parser service timeout")
        return await self._delegate.parse(request)


class CountingParser:
    def __init__(self) -> None:
        self.calls = 0
        self._delegate = PlainTextDocumentParser()

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        self.calls += 1
        return await self._delegate.parse(request)


class FlakyEmbeddingProvider:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0
        self._delegate = MockEmbeddingProvider(
            dimension=4,
            model_id="fake-embedding-v1",
        )

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        self.calls += 1
        if self.calls <= self.failures:
            raise EmbeddingProviderError("embedding timeout")
        return await self._delegate.embed(texts)


class FaultyRepository:
    def __init__(
        self,
        inner: MockDocumentRepository,
        *,
        fail_target: DocumentStatus,
        fail_times: int | None,
    ) -> None:
        self.inner = inner
        self.fail_target = fail_target
        self.fail_times = fail_times

    def _should_fail(self, target: DocumentStatus) -> bool:
        if target is not self.fail_target:
            return False
        if self.fail_times is None:
            return True
        if self.fail_times <= 0:
            return False
        self.fail_times -= 1
        return True

    async def create_document(self, document: Document, version: DocumentVersion) -> None:
        await self.inner.create_document(document, version)

    async def get_document(self, document_id: str) -> Document | None:
        return await self.inner.get_document(document_id)

    async def create_version(self, version: DocumentVersion) -> None:
        await self.inner.create_version(version)

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        return await self.inner.get_version(version_id)

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        return await self.inner.get_latest_version(document_id)

    async def update_version_status(
        self,
        version_id: str,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> None:
        if self._should_fail(status):
            raise DocumentRepositoryError("repository update failed")
        await self.inner.update_version_status(
            version_id,
            status,
            indexed_at=indexed_at,
            failure=failure,
        )


def _run(
    pipeline: IngestionPipeline,
    version: DocumentVersion,
    content: bytes | None = None,
) -> IngestionOutcome:
    resolved_content = BASE_CONTENT if content is None else content
    return asyncio.run(pipeline.process(version.version_id, resolved_content))


def _pipeline(
    repository: MockDocumentRepository | FaultyRepository,
    *,
    parser: PlainTextDocumentParser | FlakyParser | CountingParser | None = None,
    embedding_provider: MockEmbeddingProvider | FlakyEmbeddingProvider | None = None,
    search_provider: RecordingSearchProvider | None = None,
    settings: IngestionSettings = BASE_SETTINGS,
    delays: list[float] | None = None,
) -> IngestionPipeline:
    return IngestionPipeline(
        parser=parser or PlainTextDocumentParser(),
        embedding_provider=embedding_provider
        or MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1"),
        repository=repository,
        search_provider=search_provider or RecordingSearchProvider(),
        settings=settings,
        clock=_clock,
        sleep=_sleep_recorder(delays if delays is not None else []),
        jitter=lambda: 0.0,
    )


def test_pipeline_ingests_text_document_to_active_with_deterministic_chunks() -> None:
    version = _version()
    repository = _seed_version(version)
    search = RecordingSearchProvider()
    pipeline = _pipeline(repository, search_provider=search)

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.failure is None
    assert outcome.attempts == 1
    assert outcome.chunks_indexed > 0

    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.ACTIVE
    assert stored.indexed_at == FIXED_NOW
    assert stored.failure is None

    parsed = asyncio.run(
        PlainTextDocumentParser().parse(
            ParseRequest(
                content=BASE_CONTENT,
                format=DocumentFormat.TEXT,
                filename=version.original_filename,
            )
        )
    )
    expected_chunks = DeterministicTextChunker().chunk(
        ChunkingRequest(
            document_id=version.document_id,
            version_id=version.version_id,
            version=version.version,
            parsed=parsed,
            declared_language=version.metadata.language,
            pipeline_version=BASE_SETTINGS.pipeline_version,
            max_tokens=BASE_SETTINGS.chunk_max_tokens,
            overlap_tokens=BASE_SETTINGS.chunk_overlap_tokens,
        )
    )
    assert list(search.indexed) == [chunk.chunk_id for chunk in expected_chunks]
    assert len(search.indexed) == outcome.chunks_indexed
    for item in search.indexed.values():
        assert item.document_metadata == version.metadata
        assert item.embedding_model_id == BASE_SETTINGS.embedding_model_id
        assert len(item.embedding) == 4


def test_pipeline_keeps_future_and_expired_versions_indexed_not_active() -> None:
    future_metadata = make_metadata(effective_from=date(2026, 2, 1))
    future_version = _version(
        metadata=future_metadata,
        version_id="ver-future",
        document_id="doc-future",
    )
    future_repository = _seed_version(future_version)
    future_outcome = _run(
        _pipeline(future_repository),
        future_version,
    )
    assert future_outcome.status is DocumentStatus.INDEXED
    assert future_outcome.chunks_indexed > 0
    stored_future = asyncio.run(future_repository.get_version(future_version.version_id))
    assert stored_future is not None
    assert stored_future.status is DocumentStatus.INDEXED
    assert stored_future.indexed_at == FIXED_NOW

    expired_metadata = make_metadata(
        effective_from=date(2025, 12, 1),
        effective_to=date(2026, 1, 1),
    )
    expired_version = _version(
        metadata=expired_metadata,
        version_id="ver-expired",
        document_id="doc-expired",
    )
    expired_repository = _seed_version(expired_version)
    expired_outcome = _run(_pipeline(expired_repository), expired_version)
    assert expired_outcome.status is DocumentStatus.INDEXED
    assert expired_outcome.chunks_indexed > 0


def test_pipeline_replay_is_idempotent_and_does_not_reprocess_active_version() -> None:
    version = _version()
    repository = _seed_version(version)
    embedding = MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1")
    search = RecordingSearchProvider()
    parser = CountingParser()
    pipeline = _pipeline(
        repository,
        parser=parser,
        embedding_provider=embedding,
        search_provider=search,
    )

    first = _run(pipeline, version)
    embedding_calls = len(embedding.requests)
    search_calls = len(search.calls)
    parser_calls = parser.calls
    second = _run(pipeline, version)

    assert first.status is DocumentStatus.ACTIVE
    assert second.status is DocumentStatus.ACTIVE
    assert second.chunks_indexed == 0
    assert second.attempts == 0
    assert len(embedding.requests) == embedding_calls
    assert len(search.calls) == search_calls
    assert parser.calls == parser_calls


def test_pipeline_activates_effective_indexed_version_without_reindexing() -> None:
    version = _version(status=DocumentStatus.INDEXED, indexed_at=FIXED_NOW)
    repository = _seed_version(version)
    search = RecordingSearchProvider()
    parser = CountingParser()
    pipeline = _pipeline(repository, parser=parser, search_provider=search)

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.chunks_indexed == 0
    assert parser.calls == 0
    assert search.calls == []
    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.ACTIVE
    assert stored.indexed_at == FIXED_NOW


def test_pipeline_content_hash_mismatch_fails_without_parsing_or_indexing() -> None:
    version = _version(content=b"original content")
    repository = _seed_version(version)
    parser = CountingParser()
    embedding = MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1")
    search = RecordingSearchProvider()
    pipeline = _pipeline(
        repository,
        parser=parser,
        embedding_provider=embedding,
        search_provider=search,
    )

    outcome = _run(pipeline, version, b"different content")

    assert outcome.status is DocumentStatus.FAILED
    assert outcome.failure is not None
    assert outcome.failure.code == "content_hash_mismatch"
    assert parser.calls == 0
    assert embedding.requests == []
    assert search.indexed == {}
    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.FAILED
    assert stored.failure is not None


@pytest.mark.parametrize(
    ("content", "expected_code"),
    [
        (b"\xff\xff invalid utf8", "malformed_document"),
        (b"", "empty_document"),
    ],
)
def test_pipeline_marks_permanent_parser_failures_failed_without_retry(
    content: bytes,
    expected_code: str,
) -> None:
    version = _version(content=content)
    repository = _seed_version(version)
    parser = CountingParser()
    search = RecordingSearchProvider()
    pipeline = _pipeline(repository, parser=parser, search_provider=search)

    outcome = _run(pipeline, version, content)

    assert outcome.status is DocumentStatus.FAILED
    assert outcome.failure is not None
    assert outcome.failure.code == expected_code
    assert outcome.attempts == 1
    assert parser.calls == 1
    assert search.indexed == {}


def test_pipeline_retries_transient_parser_failure_then_succeeds() -> None:
    version = _version()
    repository = _seed_version(version)
    parser = FlakyParser(failures=1)
    delays: list[float] = []
    pipeline = _pipeline(
        repository,
        parser=parser,
        settings=replace(BASE_SETTINGS, max_attempts=3),
        delays=delays,
    )

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.attempts == 2
    assert parser.calls == 2
    assert delays == [1.0]
    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.ACTIVE


def test_pipeline_marks_retries_exhausted_failed() -> None:
    version = _version()
    repository = _seed_version(version)
    parser = FlakyParser(failures=10)
    delays: list[float] = []
    search = RecordingSearchProvider()
    pipeline = _pipeline(
        repository,
        parser=parser,
        settings=replace(BASE_SETTINGS, max_attempts=2),
        delays=delays,
        search_provider=search,
    )

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.FAILED
    assert outcome.failure is not None
    assert outcome.failure.code == "retries_exhausted"
    assert outcome.attempts == 2
    assert len(delays) == 1
    assert search.indexed == {}
    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.FAILED
    assert stored.failure is not None
    assert stored.failure.code == "retries_exhausted"


def test_pipeline_embedding_model_mismatch_is_permanent_and_not_indexed() -> None:
    version = _version()
    repository = _seed_version(version)
    embedding = MockEmbeddingProvider(dimension=4, model_id="wrong-model")
    search = RecordingSearchProvider()
    delays: list[float] = []
    pipeline = _pipeline(
        repository,
        embedding_provider=embedding,
        search_provider=search,
        delays=delays,
    )

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.FAILED
    assert outcome.failure is not None
    assert outcome.failure.code == "embedding_model_mismatch"
    assert outcome.attempts == 1
    assert delays == []
    assert search.indexed == {}


def test_pipeline_retries_transient_embedding_failure_then_succeeds() -> None:
    version = _version()
    repository = _seed_version(version)
    embedding = FlakyEmbeddingProvider(failures=1)
    search = RecordingSearchProvider()
    delays: list[float] = []
    pipeline = _pipeline(
        repository,
        embedding_provider=embedding,
        search_provider=search,
        settings=replace(BASE_SETTINGS, max_attempts=2),
        delays=delays,
    )

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.attempts == 2
    assert embedding.calls == 2
    assert delays == [1.0]
    assert len(search.indexed) == outcome.chunks_indexed


def test_pipeline_retries_partial_search_index_write_with_same_chunk_ids() -> None:
    version = _version()
    repository = _seed_version(version)
    search = RecordingSearchProvider(partial_failure_count=1)
    delays: list[float] = []
    pipeline = _pipeline(
        repository,
        search_provider=search,
        settings=replace(BASE_SETTINGS, max_attempts=2),
        delays=delays,
    )

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.attempts == 2
    assert delays == [1.0]
    assert len(search.calls) == 2
    assert search.calls[0] == search.calls[1]
    assert len(search.indexed) == outcome.chunks_indexed
    assert len(search.indexed) == len(set(search.indexed))


def test_pipeline_retries_transient_activation_status_update_then_succeeds() -> None:
    version = _version()
    inner_repository = _seed_version(version)
    repository = FaultyRepository(
        inner_repository,
        fail_target=DocumentStatus.ACTIVE,
        fail_times=1,
    )
    delays: list[float] = []
    search = RecordingSearchProvider()
    pipeline = _pipeline(
        repository,
        search_provider=search,
        settings=replace(BASE_SETTINGS, max_attempts=2),
        delays=delays,
    )

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.attempts == 2
    assert delays == [1.0]
    stored = asyncio.run(inner_repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.ACTIVE
    assert stored.indexed_at == FIXED_NOW


def test_pipeline_never_marks_active_when_activation_status_update_fails() -> None:
    version = _version()
    inner_repository = _seed_version(version)
    repository = FaultyRepository(
        inner_repository,
        fail_target=DocumentStatus.ACTIVE,
        fail_times=None,
    )
    delays: list[float] = []
    search = RecordingSearchProvider()
    pipeline = _pipeline(
        repository,
        search_provider=search,
        settings=replace(BASE_SETTINGS, max_attempts=2),
        delays=delays,
    )

    with pytest.raises(DocumentRepositoryError):
        _run(pipeline, version)

    stored = asyncio.run(inner_repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.INDEXED
    assert stored.indexed_at == FIXED_NOW
    assert stored.failure is None
    assert len(search.indexed) > 0


def test_pipeline_marks_failed_when_indexed_status_update_keeps_failing() -> None:
    version = _version()
    inner_repository = _seed_version(version)
    repository = FaultyRepository(
        inner_repository,
        fail_target=DocumentStatus.INDEXED,
        fail_times=None,
    )
    delays: list[float] = []
    search = RecordingSearchProvider()
    pipeline = _pipeline(
        repository,
        search_provider=search,
        settings=replace(BASE_SETTINGS, max_attempts=2),
        delays=delays,
    )

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.FAILED
    assert outcome.failure is not None
    assert outcome.failure.code == "retries_exhausted"
    assert len(delays) == 1
    stored = asyncio.run(inner_repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.FAILED


def test_pipeline_allows_explicit_retry_of_failed_version_clearing_failure() -> None:
    old_failure = VersionFailure(code="retries_exhausted", message="old failure")
    version = _version(status=DocumentStatus.FAILED, failure=old_failure)
    repository = _seed_version(version)
    pipeline = _pipeline(repository)

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.failure is None
    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.ACTIVE
    assert stored.failure is None


def test_pipeline_resumes_processing_version_redelivery() -> None:
    version = _version(status=DocumentStatus.PROCESSING)
    repository = _seed_version(version)
    pipeline = _pipeline(repository)

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.ACTIVE


def test_pipeline_rejects_terminal_non_processable_status() -> None:
    version = _version(status=DocumentStatus.SUPERSEDED)
    repository = _seed_version(version)
    parser = CountingParser()
    pipeline = _pipeline(repository, parser=parser)

    with pytest.raises(InvalidStatusTransitionError):
        _run(pipeline, version)

    assert parser.calls == 0
    stored = asyncio.run(repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.SUPERSEDED


def test_pipeline_returns_active_without_work_for_already_active_version() -> None:
    version = _version(status=DocumentStatus.ACTIVE, indexed_at=FIXED_NOW)
    repository = _seed_version(version)
    parser = CountingParser()
    search = RecordingSearchProvider()
    pipeline = _pipeline(repository, parser=parser, search_provider=search)

    outcome = _run(pipeline, version)

    assert outcome.status is DocumentStatus.ACTIVE
    assert outcome.attempts == 0
    assert outcome.chunks_indexed == 0
    assert parser.calls == 0
    assert search.calls == []
