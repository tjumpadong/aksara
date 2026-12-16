"""Uniform API error envelopes for validation, HTTP, and unexpected failures."""

import logging
from collections.abc import Mapping, Sequence

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from aksara.api.errors import ErrorCode, ErrorDetail, ErrorResponse, FieldError
from aksara.middleware import REQUEST_ID_HEADER, REQUEST_ID_SCOPE_KEY, request_id_context

_LOGGER = logging.getLogger("aksara.api")

_STATUS_CODES: dict[int, ErrorCode] = {
    400: ErrorCode.INVALID_REQUEST,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    409: ErrorCode.CONFLICT,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    422: ErrorCode.VALIDATION_FAILED,
    500: ErrorCode.INTERNAL_ERROR,
    503: ErrorCode.DEPENDENCY_UNAVAILABLE,
}
_DEFAULT_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.INVALID_REQUEST: "Malformed request.",
    ErrorCode.VALIDATION_FAILED: "Request validation failed.",
    ErrorCode.UNAUTHORIZED: "Authentication required.",
    ErrorCode.FORBIDDEN: "Access denied.",
    ErrorCode.NOT_FOUND: "Resource not found.",
    ErrorCode.CONFLICT: "Request conflicts with current state.",
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: "Unsupported media type.",
    ErrorCode.PAYLOAD_TOO_LARGE: "Request payload is too large.",
    ErrorCode.DEPENDENCY_UNAVAILABLE: "A required service is unavailable.",
    ErrorCode.INTERNAL_ERROR: "An internal server error occurred.",
}
_FIELD_MESSAGES: dict[str, str] = {
    "missing": "Field required.",
    "invalid_type": "Invalid type.",
    "too_long": "Value is too long.",
    "invalid_value": "Invalid value.",
}


def _request_id(request: Request) -> str:
    scope_value = request.scope.get(REQUEST_ID_SCOPE_KEY)
    if isinstance(scope_value, str) and scope_value:
        return scope_value
    return request_id_context.get()


def _field_path(loc: Sequence[int | str]) -> str:
    parts = [str(part) for part in loc]
    if parts and parts[0] in {"body", "query", "path", "header"}:
        parts = parts[1:]
    return ".".join(parts) if parts else "body"


def _field_code(error_type: str) -> str:
    if error_type == "missing":
        return "missing"
    if error_type.endswith("_type") or error_type.endswith("_parsing"):
        return "invalid_type"
    if "too_long" in error_type:
        return "too_long"
    return "invalid_value"


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: ErrorCode,
    message: str,
    details: Sequence[FieldError] = (),
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    body = ErrorResponse(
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
        content=body.model_dump(mode="json"),
        headers=response_headers,
    )


async def _handle_validation_error(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        return await _handle_unexpected_error(request, exc)
    errors = exc.errors()
    if any(error.get("type") == "json_invalid" for error in errors):
        return _error_response(
            request,
            status_code=400,
            code=ErrorCode.INVALID_REQUEST,
            message=_DEFAULT_MESSAGES[ErrorCode.INVALID_REQUEST],
        )
    details: list[FieldError] = []
    for error in errors:
        code = _field_code(str(error.get("type", "")))
        details.append(
            FieldError(
                field=_field_path(error.get("loc", ("body",))),
                code=code,
                message=_FIELD_MESSAGES[code],
            )
        )
    return _error_response(
        request,
        status_code=422,
        code=ErrorCode.VALIDATION_FAILED,
        message=_DEFAULT_MESSAGES[ErrorCode.VALIDATION_FAILED],
        details=details,
    )


async def _handle_http_exception(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        return await _handle_unexpected_error(request, exc)
    code = _STATUS_CODES.get(
        exc.status_code,
        ErrorCode.INTERNAL_ERROR if exc.status_code >= 500 else ErrorCode.INVALID_REQUEST,
    )
    message = _DEFAULT_MESSAGES[code]
    return _error_response(
        request,
        status_code=exc.status_code,
        code=code,
        message=message,
        headers=exc.headers,
    )


async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    _LOGGER.error(
        "api.unhandled_error",
        extra={
            "event": "api.unhandled_error",
            "error_code": ErrorCode.INTERNAL_ERROR.value,
            "error_type": type(exc).__name__,
        },
    )
    return _error_response(
        request,
        status_code=500,
        code=ErrorCode.INTERNAL_ERROR,
        message=_DEFAULT_MESSAGES[ErrorCode.INTERNAL_ERROR],
    )


def install_error_handlers(app: FastAPI) -> None:
    """Register uniform error handlers on the application."""
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unexpected_error)
