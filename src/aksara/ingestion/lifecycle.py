"""Ingestion lifecycle transitions, effective-date rules, retries, and failures."""

import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aksara.domain.enums import DocumentStatus
from aksara.domain.errors import (
    DocumentParsingError,
    DocumentRepositoryError,
    EmbeddingProviderError,
    EmptyDocumentError,
    MalformedDocumentError,
    SearchProviderError,
    UnsupportedDocumentFormatError,
)
from aksara.domain.models import DocumentMetadata, VersionFailure
from aksara.ingestion.errors import (
    ChunkingError,
    ContentHashMismatchError,
    DocumentNotFoundError,
    EmbeddingModelMismatchError,
    IngestionConfigurationError,
    InvalidStatusTransitionError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    UploadValidationError,
)

ALLOWED_TRANSITIONS: dict[DocumentStatus, frozenset[DocumentStatus]] = {
    DocumentStatus.RECEIVED: frozenset({DocumentStatus.REJECTED, DocumentStatus.STORED}),
    DocumentStatus.STORED: frozenset({DocumentStatus.PROCESSING}),
    DocumentStatus.PROCESSING: frozenset(
        {
            DocumentStatus.RETRY_PENDING,
            DocumentStatus.FAILED,
            DocumentStatus.INDEXED,
        }
    ),
    DocumentStatus.INDEXED: frozenset({DocumentStatus.ACTIVE}),
    DocumentStatus.ACTIVE: frozenset(
        {
            DocumentStatus.ARCHIVED,
            DocumentStatus.SUPERSEDED,
            DocumentStatus.DELETION_REQUESTED,
        }
    ),
    DocumentStatus.ARCHIVED: frozenset({DocumentStatus.DELETION_REQUESTED}),
    DocumentStatus.SUPERSEDED: frozenset({DocumentStatus.DELETION_REQUESTED}),
    DocumentStatus.DELETION_REQUESTED: frozenset({DocumentStatus.PURGED}),
    DocumentStatus.FAILED: frozenset({DocumentStatus.PROCESSING}),
    DocumentStatus.RETRY_PENDING: frozenset({DocumentStatus.PROCESSING}),
    DocumentStatus.REJECTED: frozenset(),
    DocumentStatus.PURGED: frozenset(),
}

PERMANENT_FAILURE_MESSAGES: dict[str, str] = {
    "unsupported_document_format": "The document format is not supported.",
    "malformed_document": "The document content is malformed or unreadable.",
    "empty_document": "The document contains no extractable text.",
    "content_hash_mismatch": "Stored content does not match the recorded hash.",
    "chunking_failed": "The document could not be split into retrieval chunks.",
    "embedding_model_mismatch": "Embedding model or dimensions do not match the index.",
    "ingestion_configuration_error": "Required ingestion configuration is missing or invalid.",
    "invalid_status_transition": "The document version is not in a processable state.",
    "document_not_found": "The document version does not exist.",
    "retries_exhausted": "Document processing failed after the maximum number of attempts.",
    "ingestion_failed": "Document processing failed.",
}


def ensure_transition_allowed(current: DocumentStatus, target: DocumentStatus) -> None:
    """Fail when a transition is outside the documented lifecycle state machine."""

    if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise InvalidStatusTransitionError(
            f"transition from {current.value} to {target.value} is not allowed"
        )


def business_today(
    timezone: str = "Asia/Bangkok",
    *,
    now: datetime | None = None,
) -> date:
    """Return the calendar date in the configured business timezone."""

    try:
        zone = ZoneInfo(timezone)
    except ZoneInfoNotFoundError as error:
        raise IngestionConfigurationError(f"unknown business timezone {timezone!r}") from error
    instant = now if now is not None else datetime.now(UTC)
    if instant.tzinfo is None:
        raise IngestionConfigurationError("clock must return a timezone-aware datetime")
    return instant.astimezone(zone).date()


def is_effective(metadata: DocumentMetadata, *, today: date) -> bool:
    """Return whether metadata is active on the inclusive business date `today`."""

    if metadata.effective_from > today:
        return False
    return metadata.effective_to is None or today <= metadata.effective_to


def is_transient_error(error: BaseException) -> bool:
    """Classify ingestion failures into transient vs permanent classes."""

    if isinstance(
        error,
        (
            EmbeddingModelMismatchError,
            UnsupportedDocumentFormatError,
            MalformedDocumentError,
            EmptyDocumentError,
            ChunkingError,
            ContentHashMismatchError,
            IngestionConfigurationError,
            InvalidStatusTransitionError,
            PayloadTooLargeError,
            UnsupportedMediaTypeError,
            UploadValidationError,
            DocumentNotFoundError,
        ),
    ):
        return False
    return isinstance(
        error,
        (
            DocumentRepositoryError,
            EmbeddingProviderError,
            SearchProviderError,
            DocumentParsingError,
            OSError,
        ),
    )


def _failure(code: str) -> VersionFailure:
    message = PERMANENT_FAILURE_MESSAGES.get(code, PERMANENT_FAILURE_MESSAGES["ingestion_failed"])
    return VersionFailure(code=code[:64], message=message[:500])


def failure_for_error(error: BaseException) -> VersionFailure:
    """Map a permanent error to a safe, client-facing `VersionFailure`."""

    if isinstance(error, UnsupportedDocumentFormatError):
        return _failure("unsupported_document_format")
    if isinstance(error, MalformedDocumentError):
        return _failure("malformed_document")
    if isinstance(error, EmptyDocumentError):
        return _failure("empty_document")
    if isinstance(error, ContentHashMismatchError):
        return _failure("content_hash_mismatch")
    if isinstance(error, ChunkingError):
        return _failure("chunking_failed")
    if isinstance(error, EmbeddingModelMismatchError):
        return _failure("embedding_model_mismatch")
    if isinstance(error, IngestionConfigurationError):
        return _failure("ingestion_configuration_error")
    if isinstance(error, InvalidStatusTransitionError):
        return _failure("invalid_status_transition")
    if isinstance(error, DocumentNotFoundError):
        return _failure("document_not_found")
    return _failure("ingestion_failed")


class VersionFailureMapper:
    """Construct safe `VersionFailure` values from ingestion errors."""

    @staticmethod
    def from_error(error: BaseException) -> VersionFailure:
        return failure_for_error(error)

    @staticmethod
    def retries_exhausted() -> VersionFailure:
        return _failure("retries_exhausted")


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded exponential backoff with jitter for transient ingestion failures."""

    max_attempts: int = 5
    base_seconds: float = 30.0
    max_seconds: float = 1800.0
    jitter_ratio: float = 0.2

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise IngestionConfigurationError("max_attempts must be at least 1")
        if self.base_seconds <= 0:
            raise IngestionConfigurationError("base_seconds must be positive")
        if self.max_seconds <= 0:
            raise IngestionConfigurationError("max_seconds must be positive")
        if not 0.0 <= self.jitter_ratio <= 1.0:
            raise IngestionConfigurationError("jitter_ratio must be between 0 and 1")

    def delay_for(self, attempt: int, *, jitter_sample: float | None = None) -> float:
        """Return retry delay for a one-based attempt number."""

        if attempt < 1:
            raise ValueError("attempt must be at least 1")
        exponential = self.base_seconds * (2 ** (attempt - 1))
        capped = min(self.max_seconds, exponential)
        sample: float = (
            (secrets.randbelow(2_000_001) - 1_000_000) / 1_000_000
            if jitter_sample is None
            else max(-1.0, min(1.0, jitter_sample))
        )
        jittered = capped * (1.0 + sample * self.jitter_ratio)
        return float(min(self.max_seconds, max(0.0, jittered)))
