"""Ingestion orchestration, status updates, retries, and failure handling."""

import asyncio
import contextlib
import hashlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import Token
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from opentelemetry import trace
from opentelemetry.trace import Span

from aksara.domain.enums import DocumentStatus
from aksara.domain.errors import DocumentRepositoryError
from aksara.domain.models import DocumentChunk, DocumentVersion, VersionFailure
from aksara.ingestion.chunker import DeterministicTextChunker
from aksara.ingestion.embeddings import (
    DEFAULT_EMBEDDING_BATCH_SIZE,
    DEFAULT_EMBEDDING_DIMENSIONS,
    DEFAULT_EMBEDDING_MODEL_ID,
    EmbeddingBatcher,
    build_indexed_chunks,
)
from aksara.ingestion.errors import (
    ChunkingError,
    ContentHashMismatchError,
    DocumentNotFoundError,
    IngestionConfigurationError,
    InvalidStatusTransitionError,
)
from aksara.ingestion.lifecycle import (
    RetryPolicy,
    VersionFailureMapper,
    business_today,
    ensure_transition_allowed,
    is_effective,
    is_transient_error,
)
from aksara.interfaces.chunker import ChunkingRequest, TextChunker
from aksara.interfaces.embeddings import EmbeddingProvider
from aksara.interfaces.parser import DocumentParser, ParsedDocument, ParseRequest
from aksara.interfaces.repository import DocumentRepository
from aksara.interfaces.search import SearchProvider
from aksara.middleware import request_id_context
from aksara.observability.fields import error_code_for
from aksara.observability.metrics import (
    record_error,
    record_ingestion_duration,
    record_ingestion_stage,
    record_retry,
)

_LOGGER = logging.getLogger("aksara.ingestion")
_TRACER = trace.get_tracer("aksara.ingestion")

Clock = Callable[[], datetime]
Sleeper = Callable[[float], Awaitable[None]]
JitterSource = Callable[[], float]


class _ActivationPersistenceError(Exception):
    """Wrap an activation status update failure after indexed state is persisted."""

    def __init__(self, error: DocumentRepositoryError) -> None:
        super().__init__(str(error))
        self.error = error


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 3)


@contextmanager
def _ingestion_stage(
    stage: str,
    version: DocumentVersion,
) -> Iterator[tuple[Span, dict[str, str | int | float | bool]]]:
    started = time.perf_counter()
    fields: dict[str, str | int | float | bool] = {}
    with _TRACER.start_as_current_span(
        f"ingestion.{stage}", record_exception=False, set_status_on_exception=False
    ) as span:
        span.set_attribute("ingestion.stage", stage)
        span.set_attribute("ingestion.document_id", version.document_id)
        span.set_attribute("ingestion.version_id", version.version_id)
        try:
            yield span, fields
        except Exception as error:
            duration_ms = _elapsed_ms(started)
            code = error_code_for(error)
            span.set_attribute("ingestion.outcome", "error")
            span.set_attribute("ingestion.error_code", code)
            _LOGGER.error(
                "ingestion.stage_failed",
                extra={
                    "event": "ingestion.stage_failed",
                    "stage": stage,
                    "outcome": "error",
                    "error_code": code,
                    "error_type": type(error).__name__,
                    "duration_ms": duration_ms,
                    "document_id": version.document_id,
                    "version_id": version.version_id,
                },
            )
            record_ingestion_stage(stage=stage, duration_ms=duration_ms, outcome="error")
            raise
        else:
            duration_ms = _elapsed_ms(started)
            fields["duration_ms"] = duration_ms
            extra: dict[str, str | int | float | bool] = {
                "event": f"ingestion.{stage}.completed",
                "stage": stage,
                "outcome": "success",
                "duration_ms": duration_ms,
                "document_id": version.document_id,
                "version_id": version.version_id,
            }
            extra.update(fields)
            for key, value in fields.items():
                if key != "duration_ms":
                    span.set_attribute(f"ingestion.{key}", value)
            span.set_attribute("ingestion.outcome", "success")
            _LOGGER.info(f"ingestion.{stage}.completed", extra=extra)
            record_ingestion_stage(stage=stage, duration_ms=duration_ms, outcome="success")


@dataclass(frozen=True)
class IngestionSettings:
    """Runtime pipelining configuration for one ingestion worker."""

    pipeline_version: str = "mvp-1"
    chunk_max_tokens: int = 500
    chunk_overlap_tokens: int = 0
    embedding_model_id: str = DEFAULT_EMBEDDING_MODEL_ID
    embedding_dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS
    embedding_batch_size: int = DEFAULT_EMBEDDING_BATCH_SIZE
    business_timezone: str = "Asia/Bangkok"
    max_attempts: int = 5
    retry_base_seconds: float = 30.0
    retry_max_seconds: float = 1800.0
    retry_jitter_ratio: float = 0.2

    def __post_init__(self) -> None:
        if not self.pipeline_version or len(self.pipeline_version) > 64:
            raise IngestionConfigurationError("pipeline_version must be 1 to 64 characters")
        if self.chunk_max_tokens < 1:
            raise IngestionConfigurationError("chunk_max_tokens must be positive")
        if self.chunk_overlap_tokens < 0 or self.chunk_overlap_tokens >= self.chunk_max_tokens:
            raise IngestionConfigurationError(
                "chunk_overlap_tokens must be non-negative and smaller than chunk_max_tokens"
            )
        if self.embedding_dimensions < 1:
            raise IngestionConfigurationError("embedding_dimensions must be positive")
        if self.embedding_batch_size < 1:
            raise IngestionConfigurationError("embedding_batch_size must be positive")
        try:
            ZoneInfo(self.business_timezone)
        except ZoneInfoNotFoundError as error:
            raise IngestionConfigurationError("unknown business timezone") from error
        RetryPolicy(
            max_attempts=self.max_attempts,
            base_seconds=self.retry_base_seconds,
            max_seconds=self.retry_max_seconds,
            jitter_ratio=self.retry_jitter_ratio,
        )

    @property
    def retry_policy(self) -> RetryPolicy:
        return RetryPolicy(
            max_attempts=self.max_attempts,
            base_seconds=self.retry_base_seconds,
            max_seconds=self.retry_max_seconds,
            jitter_ratio=self.retry_jitter_ratio,
        )


@dataclass(frozen=True)
class IngestionOutcome:
    """Result of processing one document version through ingestion."""

    version_id: str
    status: DocumentStatus
    chunks_indexed: int
    attempts: int
    failure: VersionFailure | None = None


class IngestionPipeline:
    """Process a stored version into indexed chunks and advance its lifecycle.

    The pipeline accepts source bytes directly from the caller instead of
    defining a competing storage port; the storage adapter that loads bytes by
    `version_id` is a documented contract dependency (B2).
    """

    def __init__(
        self,
        *,
        parser: DocumentParser,
        embedding_provider: EmbeddingProvider,
        repository: DocumentRepository,
        search_provider: SearchProvider,
        chunker: TextChunker | None = None,
        settings: IngestionSettings | None = None,
        clock: Clock | None = None,
        sleep: Sleeper | None = None,
        jitter: JitterSource | None = None,
    ) -> None:
        self._parser = parser
        self._chunker = chunker or DeterministicTextChunker()
        self._embedding_batcher = EmbeddingBatcher(
            embedding_provider,
            model_id=(settings.embedding_model_id if settings else DEFAULT_EMBEDDING_MODEL_ID),
            dimensions=(
                settings.embedding_dimensions if settings else DEFAULT_EMBEDDING_DIMENSIONS
            ),
            batch_size=(
                settings.embedding_batch_size if settings else DEFAULT_EMBEDDING_BATCH_SIZE
            ),
        )
        self._repository = repository
        self._search_provider = search_provider
        self._settings = settings or IngestionSettings()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sleep = sleep or asyncio.sleep
        self._jitter = jitter

    async def process(self, version_id: str, content: bytes) -> IngestionOutcome:
        """Process a document version with bounded transient retries and telemetry."""
        correlation_token: Token[str] | None = None
        if request_id_context.get() == "-":
            correlation_token = request_id_context.set(uuid.uuid4().hex)
        started = time.perf_counter()
        try:
            with _TRACER.start_as_current_span(
                "ingestion.process", record_exception=False, set_status_on_exception=False
            ) as span:
                span.set_attribute("request.id", request_id_context.get())
                span.set_attribute("ingestion.version_id", version_id)
                span.set_attribute("ingestion.pipeline_version", self._settings.pipeline_version)
                _LOGGER.info(
                    "ingestion.started",
                    extra={
                        "event": "ingestion.started",
                        "version_id": version_id,
                        "pipeline_version": self._settings.pipeline_version,
                    },
                )
                try:
                    outcome = await self._process_with_retries(version_id, content)
                except Exception as error:
                    duration_ms = _elapsed_ms(started)
                    code = error_code_for(error)
                    span.set_attribute("ingestion.outcome", "failed")
                    span.set_attribute("ingestion.error_code", code)
                    _LOGGER.error(
                        "ingestion.failed",
                        extra={
                            "event": "ingestion.failed",
                            "outcome": "failed",
                            "error_code": code,
                            "error_type": type(error).__name__,
                            "duration_ms": duration_ms,
                            "version_id": version_id,
                        },
                    )
                    record_ingestion_duration(duration_ms=duration_ms, outcome="failed")
                    record_error(stage="ingestion", error_code=code)
                    raise
                duration_ms = _elapsed_ms(started)
                span.set_attribute("ingestion.outcome", outcome.status.value)
                span.set_attribute("ingestion.attempt", outcome.attempts)
                span.set_attribute("ingestion.chunk_count", outcome.chunks_indexed)
                extra: dict[str, str | int | float | bool] = {
                    "event": "ingestion.completed",
                    "outcome": outcome.status.value,
                    "attempt": outcome.attempts,
                    "chunk_count": outcome.chunks_indexed,
                    "duration_ms": duration_ms,
                    "version_id": version_id,
                    "pipeline_version": self._settings.pipeline_version,
                }
                if outcome.failure is not None:
                    extra["error_code"] = outcome.failure.code
                    span.set_attribute("ingestion.error_code", outcome.failure.code)
                if outcome.status is DocumentStatus.FAILED:
                    failure_code = (
                        outcome.failure.code if outcome.failure is not None else "ingestion_failed"
                    )
                    extra["event"] = "ingestion.failed"
                    _LOGGER.warning("ingestion.failed", extra=extra)
                    record_error(stage="ingestion", error_code=failure_code)
                else:
                    _LOGGER.info("ingestion.completed", extra=extra)
                record_ingestion_duration(duration_ms=duration_ms, outcome=outcome.status.value)
                return outcome
        finally:
            if correlation_token is not None:
                request_id_context.reset(correlation_token)

    async def _process_with_retries(self, version_id: str, content: bytes) -> IngestionOutcome:
        attempts = 0
        last_error: Exception | None = None
        while attempts < self._settings.max_attempts:
            version = await self._repository.get_version(version_id)
            if version is None:
                raise DocumentNotFoundError(f"document version {version_id!r} was not found")

            if version.status is DocumentStatus.ACTIVE:
                return IngestionOutcome(version_id, DocumentStatus.ACTIVE, 0, attempts)

            if version.status is DocumentStatus.INDEXED:
                return await self._handle_indexed(version, attempts)

            if version.status not in {
                DocumentStatus.STORED,
                DocumentStatus.RETRY_PENDING,
                DocumentStatus.PROCESSING,
                DocumentStatus.FAILED,
            }:
                raise InvalidStatusTransitionError(
                    f"version {version_id!r} is in terminal status {version.status.value}"
                )

            attempts += 1
            if version.status is not DocumentStatus.PROCESSING:
                try:
                    await self._update_status(
                        version.version_id,
                        version.status,
                        DocumentStatus.PROCESSING,
                        indexed_at=version.indexed_at,
                        failure=None,
                    )
                except DocumentRepositoryError as error:
                    last_error = error
                    if attempts >= self._settings.max_attempts:
                        raise
                    await self._retry_wait(version.version_id, attempts, error)
                    continue

            try:
                return await self._process_version(version, content, attempts)
            except _ActivationPersistenceError as activation_error:
                # The version is indexed; never overwrite it with failed/retry_pending.
                raise activation_error.error from activation_error
            except Exception as error:
                last_error = error
                if not is_transient_error(error):
                    try:
                        await self._update_status(
                            version.version_id,
                            DocumentStatus.PROCESSING,
                            DocumentStatus.FAILED,
                            indexed_at=None,
                            failure=VersionFailureMapper.from_error(error),
                        )
                    except DocumentRepositoryError as status_error:
                        if attempts >= self._settings.max_attempts:
                            raise
                        await self._retry_wait(version.version_id, attempts, status_error)
                        continue
                    return IngestionOutcome(
                        version_id=version.version_id,
                        status=DocumentStatus.FAILED,
                        chunks_indexed=0,
                        attempts=attempts,
                        failure=VersionFailureMapper.from_error(error),
                    )

                if attempts >= self._settings.max_attempts:
                    retries_failure = VersionFailureMapper.retries_exhausted()
                    try:
                        await self._update_status(
                            version.version_id,
                            DocumentStatus.PROCESSING,
                            DocumentStatus.FAILED,
                            indexed_at=None,
                            failure=retries_failure,
                        )
                    except DocumentRepositoryError:
                        raise
                    return IngestionOutcome(
                        version_id=version.version_id,
                        status=DocumentStatus.FAILED,
                        chunks_indexed=0,
                        attempts=attempts,
                        failure=retries_failure,
                    )

                with contextlib.suppress(DocumentRepositoryError):
                    # The version remains processing; redelivery resumes safely.
                    await self._update_status(
                        version.version_id,
                        DocumentStatus.PROCESSING,
                        DocumentStatus.RETRY_PENDING,
                        indexed_at=None,
                        failure=None,
                    )
                await self._retry_wait(version.version_id, attempts, error)

        if last_error is not None:
            raise last_error
        raise InvalidStatusTransitionError("ingestion retry budget exhausted")

    async def _handle_indexed(
        self,
        version: DocumentVersion,
        attempts: int,
    ) -> IngestionOutcome:
        now = self._clock()
        if not is_effective(
            version.metadata,
            today=business_today(self._settings.business_timezone, now=now),
        ):
            return IngestionOutcome(version.version_id, DocumentStatus.INDEXED, 0, attempts)
        while attempts < self._settings.max_attempts:
            attempts += 1
            try:
                await self._update_status(
                    version.version_id,
                    DocumentStatus.INDEXED,
                    DocumentStatus.ACTIVE,
                    indexed_at=version.indexed_at,
                    failure=None,
                )
                return IngestionOutcome(version.version_id, DocumentStatus.ACTIVE, 0, attempts)
            except DocumentRepositoryError as error:
                if attempts >= self._settings.max_attempts:
                    raise
                await self._retry_wait(version.version_id, attempts, error)
        return IngestionOutcome(version.version_id, DocumentStatus.INDEXED, 0, attempts)

    async def _process_version(
        self,
        version: DocumentVersion,
        content: bytes,
        attempts: int,
    ) -> IngestionOutcome:
        self._verify_content_hash(version, content)
        with _ingestion_stage("parse", version) as (_, fields):
            parsed = await self._parser.parse(
                ParseRequest(
                    content=content,
                    format=version.format,
                    filename=version.original_filename,
                )
            )
            fields["page_count"] = len(parsed.pages)
        with _ingestion_stage("chunk", version) as (_, fields):
            chunks = self._chunk(version, parsed)
            fields["chunk_count"] = len(chunks)
        with _ingestion_stage("embedding", version) as (_, fields):
            vectors = await self._embedding_batcher.embed_chunks(chunks)
            fields["chunk_count"] = len(chunks)
            fields["model_id"] = self._settings.embedding_model_id
        with _ingestion_stage("index", version) as (_, fields):
            indexed_chunks = build_indexed_chunks(
                chunks,
                version.metadata,
                vectors,
                embedding_model_id=self._settings.embedding_model_id,
            )
            await self._search_provider.index_chunks(indexed_chunks)
            fields["chunk_count"] = len(chunks)

        now = self._clock()
        effective_today = is_effective(
            version.metadata,
            today=business_today(self._settings.business_timezone, now=now),
        )
        await self._update_status(
            version.version_id,
            DocumentStatus.PROCESSING,
            DocumentStatus.INDEXED,
            indexed_at=now,
            failure=None,
        )

        if effective_today:
            while True:
                try:
                    await self._update_status(
                        version.version_id,
                        DocumentStatus.INDEXED,
                        DocumentStatus.ACTIVE,
                        indexed_at=now,
                        failure=None,
                    )
                    return IngestionOutcome(
                        version.version_id,
                        DocumentStatus.ACTIVE,
                        len(chunks),
                        attempts,
                    )
                except DocumentRepositoryError as error:
                    # The version remains indexed and not retrievable as active.
                    if attempts >= self._settings.max_attempts:
                        raise _ActivationPersistenceError(error) from error
                    await self._retry_wait(version.version_id, attempts, error)
                    attempts += 1
        return IngestionOutcome(
            version.version_id,
            DocumentStatus.INDEXED,
            len(chunks),
            attempts,
        )

    def _chunk(self, version: DocumentVersion, parsed: ParsedDocument) -> list[DocumentChunk]:
        try:
            chunks = self._chunker.chunk(
                ChunkingRequest(
                    document_id=version.document_id,
                    version_id=version.version_id,
                    version=version.version,
                    parsed=parsed,
                    declared_language=version.metadata.language,
                    pipeline_version=self._settings.pipeline_version,
                    max_tokens=self._settings.chunk_max_tokens,
                    overlap_tokens=self._settings.chunk_overlap_tokens,
                )
            )
        except ChunkingError:
            raise
        except Exception as error:
            raise ChunkingError("document chunking failed") from error
        if not chunks:
            raise ChunkingError("document chunking returned no chunks")
        return list(chunks)

    @staticmethod
    def _verify_content_hash(version: DocumentVersion, content: bytes) -> None:
        actual_hash = hashlib.sha256(content).hexdigest()
        if actual_hash != version.content_hash:
            raise ContentHashMismatchError("stored content hash does not match version metadata")

    async def _update_status(
        self,
        version_id: str,
        current: DocumentStatus,
        target: DocumentStatus,
        *,
        indexed_at: datetime | None,
        failure: VersionFailure | None,
    ) -> None:
        ensure_transition_allowed(current, target)
        await self._repository.update_version_status(
            version_id,
            target,
            indexed_at=indexed_at,
            failure=failure,
        )

    async def _retry_wait(
        self,
        version_id: str,
        attempt: int,
        error: BaseException,
    ) -> None:
        code = error_code_for(error)
        _LOGGER.warning(
            "ingestion.retry_scheduled",
            extra={
                "event": "ingestion.retry_scheduled",
                "outcome": "retrying",
                "attempt": attempt,
                "error_code": code,
                "error_type": type(error).__name__,
                "version_id": version_id,
            },
        )
        record_retry(stage="ingestion", error_code=code)
        await self._wait(attempt)

    async def _wait(self, attempt: int) -> None:
        policy = self._settings.retry_policy
        sample = self._jitter() if self._jitter is not None else None
        delay = policy.delay_for(attempt, jitter_sample=sample)
        await self._sleep(delay)
