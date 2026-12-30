"""Ingestion orchestration, status updates, retries, and failure handling."""

import asyncio
import contextlib
import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

Clock = Callable[[], datetime]
Sleeper = Callable[[float], Awaitable[None]]
JitterSource = Callable[[], float]


class _ActivationPersistenceError(Exception):
    """Wrap an activation status update failure after indexed state is persisted."""

    def __init__(self, error: DocumentRepositoryError) -> None:
        super().__init__(str(error))
        self.error = error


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
        """Process a document version with bounded transient retries."""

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
                    await self._wait(attempts)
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
                    except DocumentRepositoryError:
                        if attempts >= self._settings.max_attempts:
                            raise
                        await self._wait(attempts)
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
                await self._wait(attempts)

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
            except DocumentRepositoryError:
                if attempts >= self._settings.max_attempts:
                    raise
                await self._wait(attempts)
        return IngestionOutcome(version.version_id, DocumentStatus.INDEXED, 0, attempts)

    async def _process_version(
        self,
        version: DocumentVersion,
        content: bytes,
        attempts: int,
    ) -> IngestionOutcome:
        self._verify_content_hash(version, content)
        parsed = await self._parser.parse(
            ParseRequest(
                content=content,
                format=version.format,
                filename=version.original_filename,
            )
        )
        chunks = self._chunk(version, parsed)
        vectors = await self._embedding_batcher.embed_chunks(chunks)
        indexed_chunks = build_indexed_chunks(
            chunks,
            version.metadata,
            vectors,
            embedding_model_id=self._settings.embedding_model_id,
        )
        await self._search_provider.index_chunks(indexed_chunks)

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
                    await self._wait(attempts)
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

    async def _wait(self, attempt: int) -> None:
        policy = self._settings.retry_policy
        sample = self._jitter() if self._jitter is not None else None
        delay = policy.delay_for(attempt, jitter_sample=sample)
        await self._sleep(delay)
