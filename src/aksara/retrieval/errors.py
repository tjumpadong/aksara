"""Retrieval-internal errors that adapters translate at the shared boundary."""


class RetrievalConfigurationError(Exception):
    """Raised when retrieval configuration or index identity is invalid."""


class AuthorizationPolicyError(Exception):
    """Raised when the authorization policy cannot compile a fail-closed filter."""


class AuthorizationDeniedError(Exception):
    """Raised when a caller has no query role and cannot receive results."""


class IndexRecordMappingError(Exception):
    """Raised when a search index record is missing required contract fields."""
