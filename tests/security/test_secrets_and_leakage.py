from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

import aksara.generation.interpreter as generation_interpreter
import aksara.generation.service as generation_service
from aksara.config import Settings
from aksara.generation.config import RagConfig
from aksara.generation.service import RagService
from aksara.main import create_app
from aksara.telemetry import JsonLogFormatter, redact_sensitive_text
from tests.fakes.llm import MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)
from tests.support.rag import build_service

REPO_ROOT = Path(__file__).resolve().parents[2]
SECRET_NAME_PATTERN = re.compile(
    r"(PASSWORD|SECRET|API_KEY|PRIVATE_KEY|CONNECTION_STRING|CREDENTIAL|DATABASE_URL|"
    r"(?:^|_)TOKEN$)",
    re.IGNORECASE,
)


class _RecordHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self.setFormatter(JsonLogFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


@contextmanager
def _capture_logs(*names: str) -> Iterator[list[str]]:
    handler = _RecordHandler()
    loggers = [logging.getLogger(name) for name in names]
    states = [(logger, logger.level, logger.propagate) for logger in loggers]
    for logger in loggers:
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        logger.addHandler(handler)
    try:
        yield handler.lines
    finally:
        for logger, level, propagate in states:
            logger.removeHandler(handler)
            logger.setLevel(level)
            logger.propagate = propagate


def _record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="aksara.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_settings_redact_secret_values_in_repr_and_str() -> None:
    database_secret = "postgresql://aksara:canary-db-password@localhost:5432/aksara"
    langfuse_secret = "canary-langfuse-secret-key"
    langfuse_public = "canary-langfuse-public-key"
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=database_secret,
        langfuse_public_key=langfuse_public,
        langfuse_secret_key=langfuse_secret,
    )

    rendered = f"{settings!r}\n{settings}"
    assert "canary-db-password" not in rendered
    assert database_secret not in rendered
    assert langfuse_secret not in rendered
    assert langfuse_public not in rendered
    assert "**********" in rendered


def test_auth_settings_reject_insecure_or_invalid_values() -> None:
    with pytest.raises(ValidationError) as insecure_issuer:
        Settings(
            _env_file=None,
            app_env="test",
            auth_issuer="http://issuer.aksara.test",
        )
    assert "AUTH_ISSUER" in str(insecure_issuer.value)

    with pytest.raises(ValidationError) as blank_audience:
        Settings(
            _env_file=None,
            app_env="test",
            auth_audience="   ",
        )
    assert "AUTH_AUDIENCE" in str(blank_audience.value)

    with pytest.raises(ValidationError) as oversized_cache:
        Settings(
            _env_file=None,
            app_env="test",
            AKSARA_AUTH_JWKS_CACHE_SECONDS="301",
        )
    assert "AKSARA_AUTH_JWKS_CACHE_SECONDS" in str(oversized_cache.value)


def test_env_example_contains_no_secret_values() -> None:
    content = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assignments = [
        line.strip()
        for line in content.splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    ]
    assert assignments
    for assignment in assignments:
        name, _, value = assignment.partition("=")
        if SECRET_NAME_PATTERN.search(name):
            assert value.strip() == "", f"{name} must not contain a default secret value"


def test_secret_env_name_pattern_covers_database_url() -> None:
    for name in ("DATABASE_URL", "POSTGRES_PASSWORD", "LANGFUSE_SECRET_KEY", "API_TOKEN"):
        assert SECRET_NAME_PATTERN.search(name)
    assert SECRET_NAME_PATTERN.search("AUTH_ISSUER") is None


def test_gitignore_covers_environment_and_key_material() -> None:
    ignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    normalized = {line.strip() for line in ignore}
    for required in (".env", ".env.*", "!.env.example", "*.pem", "*.key", "credentials.json"):
        assert required in normalized


def test_tracked_files_exclude_env_and_key_material() -> None:
    git_executable = shutil.which("git")
    if git_executable is None or not (REPO_ROOT / ".git").exists():
        pytest.skip("git checkout is required for the tracked-files check")
    result = subprocess.run(  # noqa: S603
        [git_executable, "ls-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    tracked = [line for line in result.stdout.splitlines() if line]
    assert tracked
    for path in tracked:
        name = Path(path).name
        if name == ".env.example":
            continue
        assert not name.startswith(".env"), f"tracked environment file: {path}"
        assert not name.endswith((".pem", ".key", ".p12", ".pfx")), f"tracked key file: {path}"
        assert name != "credentials.json"


def test_source_tree_contains_no_private_keys_or_cloud_key_literals() -> None:
    suspicious = (
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        re.compile(r"\b(?:accountkey|sharedaccesskey)=[A-Za-z0-9+/=]{20,}", re.IGNORECASE),
    )
    for path in sorted((REPO_ROOT / "src").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for pattern in suspicious:
            assert pattern.search(text) is None, f"possible credential literal in {path}"


def test_log_formatter_redacts_credentials_and_drops_unapproved_fields() -> None:
    message = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signaturevalue "
        "password=hunter2 token=abc123 "
        "postgresql://aksara:dbpass@database.internal/aksara"
    )
    record = _record(
        message,
        event="audit.test",
        outcome="deny",
        document_id="doc-opaque-1",
        question="CANARY-QUESTION-CONTENT",
        document_content="CANARY-DOCUMENT-CONTENT",
        token_value="CANARY-EXTRA-FIELD",
    )

    payload = json.loads(JsonLogFormatter().format(record))

    rendered = json.dumps(payload)
    for secret in (
        "eyJhbGciOiJIUzI1NiJ9",
        "hunter2",
        "abc123",
        "dbpass",
        "CANARY-QUESTION-CONTENT",
        "CANARY-DOCUMENT-CONTENT",
        "CANARY-EXTRA-FIELD",
    ):
        assert secret not in rendered
    assert "[REDACTED" in payload["message"]
    assert payload["document_id"] == "doc-opaque-1"
    assert "question" not in payload
    assert "document_content" not in payload
    assert "token_value" not in payload


def test_log_formatter_redacts_exception_text() -> None:
    try:
        raise RuntimeError("password=exception-secret Bearer tokencanary1234")
    except RuntimeError:
        record = _record("request.failed", exc_info=sys.exc_info())

    payload = json.loads(JsonLogFormatter().format(record))

    assert "exception-secret" not in payload["exception"]
    assert "tokencanary1234" not in payload["exception"]


def test_http_exception_details_are_not_exposed_to_clients() -> None:
    app = create_app(Settings(_env_file=None, app_env="test"))

    @app.get("/canary-error")
    async def canary_error() -> None:
        raise HTTPException(status_code=400, detail="CANARY-INTERNAL-DETAIL")

    with TestClient(app) as client:
        response = client.get("/canary-error")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert "CANARY-INTERNAL-DETAIL" not in response.text


def test_redact_sensitive_text_handles_json_and_cloud_credentials() -> None:
    raw = (
        'provider response {"token": "canary-json-token", '
        '"password": "canary-json-password"} '
        "Endpoint=sb://demo.servicebus.windows.net/;"
        "SharedAccessKeyName=RootManageSharedAccessKey;"
        "SharedAccessKey=canary-shared-key;AccountKey=canary-account-key"
    )

    redacted = redact_sensitive_text(raw)

    for secret in (
        "canary-json-token",
        "canary-json-password",
        "canary-shared-key",
        "canary-account-key",
    ):
        assert secret not in redacted
    assert "[REDACTED]" in redacted


def test_redact_sensitive_text_handles_private_keys() -> None:
    redacted = redact_sensitive_text(
        "-----BEGIN RSA PRIVATE KEY-----material-----END RSA PRIVATE KEY-----"
    )
    assert "material" not in redacted
    assert "[REDACTED_PRIVATE_KEY]" in redacted


def test_workflow_logs_exclude_document_question_and_token_canaries() -> None:
    document_canary = "DOCUMENT-CANARY-CONTENT-9f2a"
    question_canary = "QUESTION-CANARY-TEXT-4c1d"
    token_canary = "TOKEN-CANARY-7e3b"
    metadata = make_metadata(title="Synthetic Security Notice")
    version = make_document_version(
        document_id="doc-log-scan",
        version_id="ver-log-scan-001",
        metadata=metadata,
        content=document_canary.encode("utf-8"),
    )
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id="chk-log-scan-001",
        document_id="doc-log-scan",
        version_id="ver-log-scan-001",
        text=f"Report suspicious email. {document_canary}",
    )
    result = make_search_result(chunk=chunk, metadata=metadata)
    service = build_service(
        search_provider=MockSearchProvider([result]),
        repository=repository,
        llm_provider=MockLLMProvider(),
    )

    with _capture_logs("aksara.audit", "aksara.generation") as lines:
        outcome = asyncio.run(
            service.answer_question(
                f"{question_canary} {token_canary}",
                make_user_context(roles=("employee",), department="operations"),
            )
        )

    joined = "\n".join(lines)
    assert outcome.answer.disposition.value == "answered"
    assert "query.completed" in joined
    assert document_canary not in joined
    assert question_canary not in joined
    assert token_canary not in joined


def test_rag_spans_exclude_question_and_document_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document_canary = "SPAN-DOCUMENT-CANARY-55aa"
    question_canary = "SPAN-QUESTION-CANARY-66bb"
    metadata = make_metadata(title="Synthetic Span Notice")
    version = make_document_version(
        document_id="doc-span-scan",
        version_id="ver-span-scan-001",
        metadata=metadata,
        content=document_canary.encode("utf-8"),
    )
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id="chk-span-scan-001",
        document_id="doc-span-scan",
        version_id="ver-span-scan-001",
        text=f"Inspect the valve. {document_canary}",
    )
    result = make_search_result(chunk=chunk, metadata=metadata)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("security-test")
    monkeypatch.setattr(generation_service, "_TRACER", tracer)
    monkeypatch.setattr(generation_interpreter, "_TRACER", tracer)
    service: RagService = build_service(
        search_provider=MockSearchProvider([result]),
        repository=repository,
        llm_provider=MockLLMProvider(),
        config=RagConfig(llm_retry_base_seconds=0.0),
    )

    asyncio.run(
        service.answer_question(
            f"{question_canary} what should be inspected?",
            make_user_context(roles=("employee",), department="operations"),
        )
    )
    provider.shutdown()
    spans = exporter.get_finished_spans()

    assert spans
    serialized = " ".join(
        f"{dict(span.attributes or {})} {span.name} {span.events}" for span in spans
    )
    assert "rag.query" in serialized
    assert "rag.citation_validation" in serialized
    assert document_canary not in serialized
    assert question_canary not in serialized
