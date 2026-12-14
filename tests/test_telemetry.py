import json
import logging

from aksara.middleware import request_id_context
from aksara.telemetry import JsonLogFormatter


def make_record(message: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="aksara.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )


def test_json_log_includes_request_id() -> None:
    token = request_id_context.set("request-42")
    try:
        payload = json.loads(JsonLogFormatter().format(make_record("processed")))
    finally:
        request_id_context.reset(token)

    assert payload["level"] == "INFO"
    assert payload["logger"] == "aksara.test"
    assert payload["message"] == "processed"
    assert payload["request_id"] == "request-42"


def test_json_log_uses_placeholder_without_request_id() -> None:
    payload = json.loads(JsonLogFormatter().format(make_record("startup")))

    assert payload["request_id"] == "-"
