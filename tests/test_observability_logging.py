import io
import json
import logging
import sys

import pytest
from opentelemetry import trace

from aksara.config import Settings
from aksara.middleware import request_id_context
from aksara.observability.logging import JsonLogFormatter, configure_logging, redact_text
from tests.support.telemetry import ensure_telemetry_providers


def _record(message: str, *, exc_info: object = None) -> logging.LogRecord:
    return logging.LogRecord(
        name="aksara.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=exc_info,  # type: ignore[arg-type]
    )


def test_json_log_includes_service_environment_and_allowed_extras() -> None:
    record = _record("processed")
    record.event = "test.processed"
    record.document_id = "doc-opaque-1"
    record.input_tokens = 42
    record.estimated_cost_usd = 0.000123
    record.outcome = "success"

    payload = json.loads(
        JsonLogFormatter(service_name="aksara-api", environment="test").format(record)
    )

    assert payload["service"] == "aksara-api"
    assert payload["environment"] == "test"
    assert payload["event"] == "test.processed"
    assert payload["document_id"] == "doc-opaque-1"
    assert payload["input_tokens"] == 42
    assert payload["estimated_cost_usd"] == 0.000123
    assert payload["outcome"] == "success"
    assert payload["trace_id"] == "-"
    assert payload["span_id"] == "-"


def test_json_log_drops_unknown_fields_and_redacts_credentials() -> None:
    canary_token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJjYW5hcnkifQ.signaturevalue"
    canary_secret = "canary-password-value"
    canary_query = "CANARY-QUERY should never appear"
    record = _record(
        "Authorization: Bearer canary-bearer-token-123 "
        f"password={canary_secret} token={canary_token}"
    )
    record.query = canary_query
    record.authorization = f"Bearer {canary_token}"
    record.api_key = canary_secret
    record.event = f"request with Bearer {canary_token}"

    formatted = JsonLogFormatter().format(record)
    payload = json.loads(formatted)

    assert canary_query not in formatted
    assert canary_secret not in formatted
    assert canary_token not in formatted
    assert "query" not in payload
    assert "authorization" not in payload
    assert "api_key" not in payload
    assert "[REDACTED]" in payload["message"]
    assert "[REDACTED]" in payload["event"]
    assert payload["event"].startswith("request with Bearer ")


def test_redact_text_masks_basic_auth_and_quoted_secrets() -> None:
    basic = redact_text("Authorization: Basic dXNlcjpwYXNz")
    quoted = redact_text("password = 'secret with spaces'")
    double_quoted = redact_text('password = "secret with spaces"')

    assert "dXNlcjpwYXNz" not in basic
    assert "secret" not in quoted
    assert "with spaces" not in quoted
    assert "with spaces" not in double_quoted
    assert "[REDACTED]" in basic
    assert "[REDACTED]" in quoted
    assert "[REDACTED]" in double_quoted


def test_json_log_redacts_credentials_in_exception_text() -> None:
    canary_token = "canary-bearer-token-123"
    try:
        raise ValueError(f"failed with Authorization: Bearer {canary_token}")
    except ValueError:
        exc_info = sys.exc_info()
    record = _record("failed", exc_info=exc_info)

    formatted = JsonLogFormatter().format(record)
    payload = json.loads(formatted)

    assert canary_token not in formatted
    assert "[REDACTED]" in payload["exception"]


def test_json_log_includes_active_trace_and_span_ids() -> None:
    ensure_telemetry_providers()
    tracer = trace.get_tracer("aksara.test")
    token = request_id_context.set("trace-correlation-1")
    try:
        with tracer.start_as_current_span("test.span") as span:
            payload = json.loads(JsonLogFormatter().format(_record("inside")))
            span_context = span.get_span_context()
            assert payload["trace_id"] == f"{span_context.trace_id:032x}"
            assert payload["span_id"] == f"{span_context.span_id:016x}"
            assert payload["request_id"] == "trace-correlation-1"
    finally:
        request_id_context.reset(token)


def test_configure_logging_outputs_json_with_service_and_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    root = logging.getLogger()
    previous_handlers = list(root.handlers)
    previous_level = root.level
    try:
        configure_logging("INFO", service_name="aksara-api", environment="test")
        logging.getLogger("aksara.test").info(
            "startup",
            extra={"event": "test.startup", "outcome": "success"},
        )
    finally:
        root.handlers.clear()
        for handler in previous_handlers:
            root.addHandler(handler)
        root.setLevel(previous_level)

    payload = json.loads(stream.getvalue().strip())
    assert payload["service"] == "aksara-api"
    assert payload["environment"] == "test"
    assert payload["event"] == "test.startup"
    assert payload["message"] == "startup"


def test_observability_settings_parse_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AKSARA_OBSERVABILITY_CONSOLE_EXPORT", "true")
    monkeypatch.setenv("AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS", "5")
    monkeypatch.setenv("AKSARA_LLM_INPUT_COST_PER_MILLION_USD", "2.5")
    monkeypatch.setenv("AKSARA_LLM_OUTPUT_COST_PER_MILLION_USD", "10")

    settings = Settings(_env_file=None)

    assert settings.observability_console_export is True
    assert settings.observability_metrics_interval_seconds == 5.0
    assert settings.llm_input_cost_per_million_usd == 2.5
    assert settings.llm_output_cost_per_million_usd == 10.0


def test_observability_settings_reject_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic import ValidationError

    monkeypatch.setenv("AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)

    monkeypatch.setenv("AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS", "60")
    monkeypatch.setenv("AKSARA_LLM_INPUT_COST_PER_MILLION_USD", "-1")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
