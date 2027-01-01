import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from opentelemetry import trace
from starlette.requests import Request
from starlette.responses import Response

from aksara.observability.metrics import http_outcome, record_http_request

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}")
request_id_context: ContextVar[str] = ContextVar("request_id", default="-")
_LOGGER = logging.getLogger("aksara.api")


async def add_request_id(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    request_id = _resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
    request.state.request_id = request_id
    token = request_id_context.set(request_id)
    started = time.perf_counter()
    _set_span_request_id(request_id)
    try:
        response = await call_next(request)
    except Exception:
        _observe_request(request, status_code=500, started=started)
        raise
    else:
        response.headers[REQUEST_ID_HEADER] = request_id
        _observe_request(request, status_code=response.status_code, started=started)
        return response
    finally:
        request_id_context.reset(token)


def _resolve_request_id(candidate: str | None) -> str:
    if candidate is not None and REQUEST_ID_PATTERN.fullmatch(candidate):
        return candidate
    return uuid.uuid4().hex


def resolve_correlation_id(request_id: str | None = None) -> str:
    """Return a supplied or active correlation ID, generating one when absent."""
    if request_id:
        return request_id
    current = request_id_context.get()
    if current != "-":
        return current
    return uuid.uuid4().hex


@contextmanager
def correlation_context(request_id: str) -> Iterator[None]:
    """Bind a request or correlation identifier for the enclosed operation."""
    if request_id_context.get() == request_id:
        yield
        return
    token = request_id_context.set(request_id)
    try:
        yield
    finally:
        request_id_context.reset(token)


def _set_span_request_id(request_id: str) -> None:
    span = trace.get_current_span()
    if span.is_recording():
        span.set_attribute("request.id", request_id)


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path
    return "unmatched"


def _observe_request(request: Request, *, status_code: int, started: float) -> None:
    duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
    route = _route_template(request)
    method = request.method
    outcome = http_outcome(status_code)
    span = trace.get_current_span()
    if span.is_recording():
        span.set_attribute("http.route", route)
    level = logging.INFO
    if status_code >= 500:
        level = logging.ERROR
    elif status_code >= 400:
        level = logging.WARNING
    _LOGGER.log(
        level,
        "api.request.completed",
        extra={
            "event": "api.request.completed",
            "outcome": outcome,
            "status_code": status_code,
            "duration_ms": duration_ms,
            "http_method": method,
            "http_route": route,
        },
    )
    record_http_request(
        method=method,
        route=route,
        status_code=status_code,
        duration_ms=duration_ms,
    )
