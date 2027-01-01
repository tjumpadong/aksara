"""OpenTelemetry tracing configuration and HTTP instrumentation."""

from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import Event, ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import Status

from aksara.config import Settings
from aksara.observability.resource import build_resource

_URL_ATTRIBUTES = frozenset({"http.url", "url.full"})
_TARGET_ATTRIBUTES = frozenset({"http.target"})
_QUERY_ATTRIBUTES = frozenset({"url.query"})


def _strip_url_query(value: str) -> str:
    try:
        parts = urlsplit(value)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        return value.split("?", 1)[0].split("#", 1)[0]


def _sanitize_attributes(attributes: Mapping[str, Any] | None) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    for key, value in (attributes or {}).items():
        name = key.lower()
        if name in _QUERY_ATTRIBUTES or name.endswith(".query"):
            continue
        if isinstance(value, str) and name in _URL_ATTRIBUTES:
            value = _strip_url_query(value)
        elif isinstance(value, str) and name in _TARGET_ATTRIBUTES:
            value = value.split("?", 1)[0]
        sanitized[key] = value
    return sanitized


def _sanitize_span(span: ReadableSpan) -> ReadableSpan:
    status = span.status
    if status.description:
        status = Status(status_code=status.status_code)
    events = tuple(
        Event(
            name=event.name,
            attributes=_sanitize_attributes(event.attributes),
            timestamp=event.timestamp,
        )
        for event in span.events
        if event.name != "exception"
    )
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=_sanitize_attributes(span.attributes),
        events=events,
        links=span.links,
        kind=span.kind,
        instrumentation_scope=span.instrumentation_scope,
        status=status,
        start_time=span.start_time,
        end_time=span.end_time,
    )


class SanitizingSpanExporter(SpanExporter):
    """Remove raw error and query data before spans reach any exporter."""

    def __init__(self, exporter: SpanExporter) -> None:
        self._exporter = exporter

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._exporter.export(tuple(_sanitize_span(span) for span in spans))

    def shutdown(self) -> None:
        self._exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)


def build_tracer_provider(
    settings: Settings,
    *,
    extra_exporters: Sequence[SpanExporter] = (),
) -> TracerProvider | None:
    """Build a tracer provider when at least one span exporter is configured."""
    processors: list[SpanProcessor] = []
    if settings.otel_exporter_otlp_endpoint is not None:
        processors.append(
            BatchSpanProcessor(
                SanitizingSpanExporter(
                    OTLPSpanExporter(
                        endpoint=_trace_endpoint(str(settings.otel_exporter_otlp_endpoint))
                    )
                )
            )
        )
    if settings.observability_console_export:
        processors.append(SimpleSpanProcessor(SanitizingSpanExporter(ConsoleSpanExporter())))
    for exporter in extra_exporters:
        processors.append(SimpleSpanProcessor(SanitizingSpanExporter(exporter)))
    if not processors:
        return None
    provider = TracerProvider(resource=build_resource(settings))
    for processor in processors:
        provider.add_span_processor(processor)
    return provider


def configure_tracing(settings: Settings) -> TracerProvider | None:
    """Export OpenTelemetry spans to configured exporters."""
    provider = build_tracer_provider(settings)
    if provider is not None:
        trace.set_tracer_provider(provider)
    return provider


def instrument_app(app: FastAPI) -> None:
    """Instrument HTTP requests with OpenTelemetry, excluding health probes."""
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready")


def _trace_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    for suffix in ("/v1/traces", "/v1/metrics"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return f"{base}/v1/traces"
