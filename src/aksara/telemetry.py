import json
import logging
import re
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
    "action",
    "principal_id",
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
_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{4,}"),
        "Bearer [REDACTED]",
    ),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),
        "[REDACTED_JWT]",
    ),
    (
        re.compile(
            r"(?i)\b(postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|rediss|amqp)://"
            r"[^/\s:@]+:[^@\s]+@"
        ),
        r"\1://[REDACTED]@",
    ),
    (
        re.compile(
            r"(?i)(?<![A-Za-z0-9])(?P<quote>[\"']?)"
            r"(?P<name>password|passwd|client[_-]?secret|secret(?:[_-]?key)?|token|"
            r"api[_-]?key|authorization|connection[_-]?string|private[_-]?key|"
            r"accountkey|sharedaccesskey|sharedaccesssignature|credential|sig)"
            r"(?P=quote)\s*(?P<sep>[:=])\s*"
            r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
        ),
        r"\g<quote>\g<name>\g<quote>\g<sep>[REDACTED]",
    ),
    (
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)",
            re.DOTALL,
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
)


def redact_sensitive_text(value: str) -> str:
    """Redact credentials, bearer tokens, and private keys from log text."""
    redacted = value
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, LogValue] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
            "request_id": request_id_context.get(),
        }
        for field in _EXTRA_LOG_FIELDS:
            value = getattr(record, field, None)
            if isinstance(value, str):
                payload[field] = redact_sensitive_text(value)
            elif value is not None and isinstance(value, int | float | bool):
                payload[field] = value
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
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
