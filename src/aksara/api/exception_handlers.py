import logging
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from aksara.api.errors import ErrorCode, ErrorDetail, ErrorResponse, FieldError
from aksara.config import ConfigurationError
from aksara.domain.errors import (
    AksaraError,
    DocumentParsingError,
    DocumentRepositoryError,
    DuplicateDocumentVersionError,
    EmbeddingProviderError,
    LLMProviderError,
    SearchProviderError,
    UnsupportedDocumentFormatError,
)
from aksara.middleware import (
    REQUEST_ID_HEADER,
    REQUEST_ID_PATTERN,
    correlation_context,
    request_id_context,
)
from aksara.observability.metrics import record_error

logger = logging.getLogger(__name__)

_STATUS_CODE_MAP: Mapping[int, ErrorCode] = {
    400: ErrorCode.INVALID_REQUEST,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    409: ErrorCode.CONFLICT,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    422: ErrorCode.VALIDATION_FAILED,
    503: ErrorCode.DEPENDENCY_UNAVAILABLE,
}
_DEFAULT_MESSAGES: Mapping[ErrorCode, str] = {
    ErrorCode.INVALID_REQUEST: "Invalid request.",
    ErrorCode.VALIDATION_FAILED: "Request validation failed.",
    ErrorCode.UNAUTHORIZED: "Authentication is required.",
    ErrorCode.FORBIDDEN: "Access is denied.",
    ErrorCode.NOT_FOUND: "Resource not found.",
    ErrorCode.CONFLICT: "Request conflicts with existing state.",
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: "Unsupported media type.",
    ErrorCode.PAYLOAD_TOO_LARGE: "Request payload is too large.",
    ErrorCode.DEPENDENCY_UNAVAILABLE: "A required dependency is unavailable.",
    ErrorCode.INTERNAL_ERROR: "Internal server error.",
}


def _resolve_request_id(request: Request) -> str:
    request_id = request_id_context.get()
    if request_id != "-":
        return request_id
    state_request_id = getattr(request.state, "request_id", None)
    if isinstance(state_request_id, str) and state_request_id:
        return state_request_id
    candidate = request.headers.get(REQUEST_ID_HEADER)
    if candidate is not None and REQUEST_ID_PATTERN.fullmatch(candidate):
        return candidate
    return uuid.uuid4().hex


def _error_response(
    request: Request,
    status_code: int,
    code: ErrorCode,
    message: str,
    details: Sequence[FieldError] = (),
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    request_id = _resolve_request_id(request)
    payload = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
            request_id=request_id,
            details=list(details),
        )
    )
    response_headers = dict(headers) if headers else {}
    response_headers[REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers=response_headers,
    )


def _field_path(location: Sequence[Any]) -> str:
    parts = [str(part) for part in location]
    if parts and parts[0] in {"body", "query", "path", "header", "cookie"}:
        parts = parts[1:]
    return ".".join(parts) if parts else "request"


def _field_error_code(error_type: str) -> str:
    if error_type == "missing":
        return "missing"
    if error_type in {"string_too_long", "too_long"}:
        return "too_long"
    if error_type.endswith("_type") or error_type.endswith("_parsing"):
        return "invalid_type"
    return "invalid_value"


def _log_validation_failure(error_code: ErrorCode, status_code: int) -> None:
    logger.warning(
        "request_validation_failed",
        extra={
            "event": "request_validation_failed",
            "outcome": "error",
            "error_code": error_code.value,
            "status_code": status_code,
        },
    )
    record_error(stage="api", error_code=error_code.value)


async def _handle_request_validation_error(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        return _error_response(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    errors = exc.errors()
    if any(error.get("type") == "json_invalid" for error in errors):
        _log_validation_failure(ErrorCode.INVALID_REQUEST, 400)
        return _error_response(
            request,
            400,
            ErrorCode.INVALID_REQUEST,
            _DEFAULT_MESSAGES[ErrorCode.INVALID_REQUEST],
        )
    details = [
        FieldError(
            field=_field_path(error.get("loc", ())),
            code=_field_error_code(str(error.get("type", ""))),
            message=str(error.get("msg", "Invalid value.")) or "Invalid value.",
        )
        for error in errors
    ]
    _log_validation_failure(ErrorCode.VALIDATION_FAILED, 422)
    return _error_response(
        request,
        422,
        ErrorCode.VALIDATION_FAILED,
        "Request validation failed.",
        details,
    )


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        return _error_response(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    status_code = exc.status_code
    code = _STATUS_CODE_MAP.get(status_code)
    if code is None:
        code = ErrorCode.INTERNAL_ERROR if status_code >= 500 else ErrorCode.INVALID_REQUEST
    if status_code >= 500:
        message = _DEFAULT_MESSAGES[code]
    elif isinstance(exc.detail, str) and exc.detail.strip():
        message = exc.detail
    else:
        message = _DEFAULT_MESSAGES[code]
    if status_code >= 400:
        level = logging.ERROR if status_code >= 500 else logging.WARNING
        logger.log(
            level,
            "http.request_failed",
            extra={
                "event": "http.request_failed",
                "outcome": "error",
                "error_code": code.value,
                "status_code": status_code,
            },
        )
        record_error(stage="api", error_code=code.value)
    return _error_response(request, status_code, code, message, headers=exc.headers)


def _map_aksara_error(exc: AksaraError) -> tuple[int, ErrorCode, str]:
    if isinstance(exc, UnsupportedDocumentFormatError):
        return 415, ErrorCode.UNSUPPORTED_MEDIA_TYPE, "Unsupported document format."
    if isinstance(exc, DuplicateDocumentVersionError):
        return 409, ErrorCode.CONFLICT, "Document version already exists."
    if isinstance(exc, DocumentParsingError):
        return 422, ErrorCode.VALIDATION_FAILED, "Document validation failed."
    if isinstance(
        exc,
        (DocumentRepositoryError, EmbeddingProviderError, SearchProviderError, LLMProviderError),
    ):
        return 503, ErrorCode.DEPENDENCY_UNAVAILABLE, "A required dependency is unavailable."
    return 500, ErrorCode.INTERNAL_ERROR, "Internal server error."


async def _handle_aksara_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AksaraError):
        return _error_response(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    status_code, code, message = _map_aksara_error(exc)
    logger.error(
        "request_failed",
        extra={
            "event": "request_failed",
            "outcome": "error",
            "error_code": exc.code,
            "status_code": status_code,
        },
    )
    record_error(stage="api", error_code=exc.code)
    return _error_response(request, status_code, code, message)


async def _handle_configuration_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ConfigurationError):
        return _error_response(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    logger.error(
        "configuration_unavailable",
        extra={
            "event": "configuration_unavailable",
            "outcome": "error",
            "error_code": ErrorCode.DEPENDENCY_UNAVAILABLE.value,
            "status_code": 503,
            "configuration_setting": exc.setting,
        },
    )
    record_error(stage="api", error_code=ErrorCode.DEPENDENCY_UNAVAILABLE.value)
    return _error_response(
        request,
        503,
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "A required dependency is unavailable.",
    )


async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    with correlation_context(_resolve_request_id(request)):
        logger.error(
            "unhandled_error",
            extra={
                "event": "unhandled_error",
                "outcome": "error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "status_code": 500,
                "error_type": type(exc).__name__,
            },
        )
    record_error(stage="api", error_code=ErrorCode.INTERNAL_ERROR.value)
    return _error_response(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _handle_request_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(AksaraError, _handle_aksara_error)
    app.add_exception_handler(ConfigurationError, _handle_configuration_error)
    app.add_exception_handler(Exception, _handle_unexpected_error)
