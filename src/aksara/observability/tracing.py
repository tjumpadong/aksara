"""OpenTelemetry tracing configuration and HTTP instrumentation."""

from collections.abc import Sequence

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)

from aksara.config import Settings
from aksara.observability.resource import build_resource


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
                OTLPSpanExporter(
                    endpoint=_trace_endpoint(str(settings.otel_exporter_otlp_endpoint))
                )
            )
        )
    if settings.observability_console_export:
        processors.append(SimpleSpanProcessor(ConsoleSpanExporter()))
    for exporter in extra_exporters:
        processors.append(SimpleSpanProcessor(exporter))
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
    if base.endswith("/v1/traces"):
        return base
    return f"{base}/v1/traces"
