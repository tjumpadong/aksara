import json
import logging
import sys
from datetime import UTC, datetime

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from aksara.config import LogLevel, Settings
from aksara.middleware import request_id_context

_EXTRA_LOG_FIELDS = (
    "event",
    "outcome",
    "reason_code",
    "error_code",
    "error_type",
    "model_id",
    "prompt_version",
    "input_tokens",
    "output_tokens",
    "passage_count",
    "context_tokens",
    "truncated",
    "degraded",
    "duration_ms",
    "attempt",
    "document_id",
    "version_id",
    "chunk_id",
    "citation_id",
    "status_code",
    "configuration_setting",
)

LogValue = str | int | float | bool | None


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, LogValue] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_context.get(),
        }
        for field in _EXTRA_LOG_FIELDS:
            value = getattr(record, field, None)
            if value is not None and isinstance(value, str | int | float | bool):
                payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: LogLevel) -> None:
    """Emit structured JSON logs to stdout at the configured level."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


def configure_tracing(settings: Settings) -> None:
    """Export OpenTelemetry spans over OTLP when an endpoint is configured."""
    endpoint = settings.otel_exporter_otlp_endpoint
    if endpoint is None:
        return
    provider = TracerProvider(
        resource=Resource.create(
            {
                SERVICE_NAME: settings.otel_service_name,
                "deployment.environment.name": settings.app_env,
            }
        )
    )
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=_trace_endpoint(str(endpoint))))
    )
    trace.set_tracer_provider(provider)


def instrument_app(app: FastAPI) -> None:
    """Instrument HTTP requests with OpenTelemetry, excluding health probes."""
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready")


def _trace_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/v1/traces"):
        return base
    return f"{base}/v1/traces"
