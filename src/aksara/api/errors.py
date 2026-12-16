"""Common API error response schemas and stable error codes."""

from enum import StrEnum

from pydantic import BaseModel, Field


class ErrorCode(StrEnum):
    """Stable machine-readable error codes returned by the API."""

    INVALID_REQUEST = "invalid_request"
    VALIDATION_FAILED = "validation_failed"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    DEPENDENCY_UNAVAILABLE = "dependency_unavailable"
    INTERNAL_ERROR = "internal_error"


class FieldError(BaseModel):
    """One request-field validation failure."""

    field: str = Field(min_length=1)
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ErrorDetail(BaseModel):
    """Error payload with a correlation identifier and optional field errors."""

    code: ErrorCode
    message: str = Field(min_length=1)
    request_id: str = Field(min_length=1, max_length=128)
    details: list[FieldError] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    """Uniform error envelope for every non-2xx API response."""

    error: ErrorDetail
