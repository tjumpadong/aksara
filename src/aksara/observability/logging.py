"""Structured JSON logging with centralized redaction and trace correlation."""

import json
import logging
import re
import sys
from datetime import UTC, datetime

from opentelemetry import trace

from aksara.config import LogLevel
from aksara.middleware import request_id_context

LogValue = str | int | float | bool | None

# Only these non-sensitive fields are copied from LogRecord extras. Anything
# else a call site passes is dropped rather than serialized.
LOG_EXTRA_FIELDS: tuple[str, ...] = (
    "event",
    "outcome",
    "action",
    "principal_id",
    "reason_code",
    "error_code",
    "error_type",
    "model_id",
    "prompt_version",
    "pipeline_version",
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
    "stage",
    "http_method",
    "http_route",
    "result_count",
    "candidate_count",
    "chunk_count",
    "page_count",
    "batch_count",
    "input_count",
    "finish_reason",
    "estimated_cost_usd",
)

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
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
            r"(?:(?:bearer|basic)\s+)?"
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

_service_name = "aksara"
_environment = "-"


def redact_sensitive_text(value: str) -> str:
    """Redact credentials, connection strings, and private keys from log text."""
    redacted = value
    for pattern, replacement in _SENSITIVE_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


redact_text = redact_sensitive_text


def current_trace_ids() -> tuple[str, str]:
    """Return the active OpenTelemetry trace and span identifiers, if any."""
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return "-", "-"
    return f"{span_context.trace_id:032x}", f"{span_context.span_id:016x}"


class JsonLogFormatter(logging.Formatter):
    """Serialize log records as a stable JSON object without sensitive content."""

    def __init__(
        self,
        *,
        service_name: str | None = None,
        environment: str | None = None,
    ) -> None:
        super().__init__()
        self._service_name = service_name or _service_name
        self._environment = environment or _environment

    def format(self, record: logging.LogRecord) -> str:
        trace_id, span_id = current_trace_ids()
        payload: dict[str, LogValue] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "service": self._service_name,
            "environment": self._environment,
            "message": redact_sensitive_text(record.getMessage()),
            "request_id": request_id_context.get(),
            "trace_id": trace_id,
            "span_id": span_id,
        }
        for field in LOG_EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is None or not isinstance(value, str | int | float | bool):
                continue
            payload[field] = redact_sensitive_text(value) if isinstance(value, str) else value
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(
    level: LogLevel,
    *,
    service_name: str = "aksara",
    environment: str | None = None,
) -> None:
    """Emit structured JSON logs to stdout at the configured level."""
    global _service_name, _environment
    _service_name = service_name
    _environment = environment or "-"
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter(service_name=_service_name, environment=_environment))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
