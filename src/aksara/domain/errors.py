"""Shared typed exceptions for provider and domain boundaries.

Each exception carries a stable machine-readable code. API handlers map these
errors to the error envelope in `aksara.api.errors`; adapters never leak
provider SDK exception types across interface boundaries.
"""

from typing import ClassVar


class AksaraError(Exception):
    """Base class for typed domain errors with a stable code."""

    code: ClassVar[str] = "internal_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DocumentParsingError(AksaraError):
    """Base error for document extraction failures."""

    code: ClassVar[str] = "parser_error"


class UnsupportedDocumentFormatError(DocumentParsingError):
    """Raised when a source format is outside the supported MVP set."""

    code: ClassVar[str] = "unsupported_document_format"


class MalformedDocumentError(DocumentParsingError):
    """Raised when source bytes are structurally invalid or unreadable."""

    code: ClassVar[str] = "malformed_document"


class EmptyDocumentError(DocumentParsingError):
    """Raised when extraction yields no usable text."""

    code: ClassVar[str] = "empty_document"


class DocumentRepositoryError(AksaraError):
    """Raised when the metadata store cannot complete an operation."""

    code: ClassVar[str] = "repository_unavailable"


class DuplicateDocumentVersionError(AksaraError):
    """Raised when a version already exists for the same document identity."""

    code: ClassVar[str] = "duplicate_document_version"


class EmbeddingProviderError(AksaraError):
    """Raised when the embedding provider fails after bounded retries."""

    code: ClassVar[str] = "embedding_provider_unavailable"


class SearchProviderError(AksaraError):
    """Raised when the search provider cannot complete indexing or search."""

    code: ClassVar[str] = "search_provider_unavailable"


class LLMProviderError(AksaraError):
    """Raised when the LLM provider fails after bounded retries."""

    code: ClassVar[str] = "llm_provider_unavailable"


class CitationValidationError(AksaraError):
    """Base error for citation validation failures."""

    code: ClassVar[str] = "citation_validation_failed"


class UnknownCitationError(CitationValidationError):
    """Raised when a citation does not match provided evidence."""

    code: ClassVar[str] = "unknown_citation"


class UnauthorizedCitationError(CitationValidationError):
    """Raised when a cited chunk is not authorized for the caller."""

    code: ClassVar[str] = "unauthorized_citation"
