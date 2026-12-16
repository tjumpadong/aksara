"""Typed ingestion-specific failures with stable error codes.

Shared contract errors remain in `aksara.domain.errors`. These subclasses and
additional errors cover failures specific to the ingestion boundary without
changing shared contracts.
"""

from aksara.domain.errors import AksaraError, EmbeddingProviderError


class IngestionError(AksaraError):
    """Base error raised by ingestion modules."""

    code = "ingestion_error"


class ChunkingError(IngestionError):
    """Raised when parsed content cannot be deterministically chunked."""

    code = "chunking_failed"


class EmbeddingModelMismatchError(EmbeddingProviderError):
    """Raised when embedding identity or dimensions differ from the pinned config."""

    code = "embedding_model_mismatch"


class ContentHashMismatchError(IngestionError):
    """Raised when stored source bytes do not match the version content hash."""

    code = "content_hash_mismatch"


class PayloadTooLargeError(IngestionError):
    """Raised when an uploaded file exceeds the configured size ceiling."""

    code = "payload_too_large"


class UnsupportedMediaTypeError(IngestionError):
    """Raised when an upload media type is outside the supported MVP formats."""

    code = "unsupported_media_type"


class UploadValidationError(IngestionError):
    """Raised when an upload fails boundary validation."""

    code = "validation_failed"


class InvalidStatusTransitionError(IngestionError):
    """Raised when a lifecycle transition is outside the allowed state machine."""

    code = "invalid_status_transition"


class IngestionConfigurationError(IngestionError):
    """Raised when required ingestion configuration is missing or invalid."""

    code = "ingestion_configuration_error"


class DocumentNotFoundError(IngestionError):
    """Raised when an ingestion job references an unknown version."""

    code = "document_not_found"
