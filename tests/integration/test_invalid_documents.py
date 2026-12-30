from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.models import UserContext
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.integration.api_harness import WorkflowHarness, create_harness_app
from tests.integration.factories import (
    ingest_document,
    make_components,
    make_stored_document,
)
from tests.integration.harness import InMemoryLexicalSearchProvider
from tests.support.chunker import ReferenceTextChunker

VALID_METADATA = {
    "title": "Synthetic Operations Notice",
    "owner": "operations-policy-owner",
    "department": "operations",
    "classification": "Internal",
    "language": "en",
    "effective_from": "2026-01-01",
    "effective_to": None,
    "source_reference": "synthetic-api-invalid-001",
}


def _admin_tokens() -> dict[str, UserContext]:
    return {
        "admin-token": UserContext(
            principal_id="admin-001",
            roles=frozenset({"knowledge_admin"}),
            groups=frozenset(),
            department="operations",
        ),
        "employee-token": UserContext(
            principal_id="employee-001",
            roles=frozenset({"employee"}),
            groups=frozenset(),
            department="operations",
        ),
    }


def _upload_harness(*, max_upload_bytes: int = 26_214_400) -> WorkflowHarness:
    return WorkflowHarness(
        repository=MockDocumentRepository(),
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4),
        search=InMemoryLexicalSearchProvider(),
        llm=MockLLMProvider(),
        tokens=_admin_tokens(),
        max_upload_bytes=max_upload_bytes,
    )


def _upload(
    client: TestClient,
    *,
    content: bytes,
    content_type: str = "text/plain",
    filename: str = "synthetic.txt",
    metadata: object | None = None,
    token: str | None = None,
) -> Any:
    payload = VALID_METADATA if metadata is None else metadata
    metadata_text = payload if isinstance(payload, str) else json.dumps(payload)
    auth_token = token if token is not None else "admin-token"
    return client.post(
        "/api/v1/documents",
        files={"file": (filename, content, content_type)},
        data={"metadata": metadata_text},
        headers={
            "Authorization": f"Bearer {auth_token}",
            "X-Request-ID": "invalid-upload-test",
        },
    )


def _assert_error(
    response: Any,
    *,
    status_code: int,
    code: str,
) -> dict[str, Any]:
    assert response.status_code == status_code
    body = response.json()
    assert isinstance(body, dict)
    error = body["error"]
    assert error["code"] == code
    assert error["request_id"] == response.headers["X-Request-ID"]
    return body


def test_upload_rejects_missing_auth_and_non_admin_callers() -> None:
    harness = _upload_harness()
    with TestClient(create_harness_app(harness)) as client:
        response = client.post(
            "/api/v1/documents",
            files={"file": ("synthetic.txt", b"hello", "text/plain")},
            data={"metadata": json.dumps(VALID_METADATA)},
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthorized"

        forbidden = _upload(
            client,
            content=b"hello",
            token="employee-token",
        )

    _assert_error(forbidden, status_code=403, code="forbidden")
    assert harness.pending_version_ids == []


def test_upload_rejects_missing_form_parts() -> None:
    harness = _upload_harness()
    with TestClient(create_harness_app(harness)) as client:
        response = client.post(
            "/api/v1/documents",
            files={"file": ("synthetic.txt", b"hello", "text/plain")},
            headers={"Authorization": "Bearer admin-token"},
        )

    error = _assert_error(response, status_code=422, code="validation_failed")
    fields = {detail["field"] for detail in error["error"]["details"]}
    assert "metadata" in fields
    assert harness.pending_version_ids == []


def test_upload_rejects_invalid_metadata_fields() -> None:
    harness = _upload_harness()
    invalid_metadata_cases: list[tuple[object, str]] = [
        ({**VALID_METADATA, "classification": "Public"}, "metadata.classification"),
        ({**VALID_METADATA, "unexpected": "value"}, "metadata.unexpected"),
        (
            {
                **VALID_METADATA,
                "effective_from": "2026-02-01",
                "effective_to": "2026-01-31",
            },
            "metadata",
        ),
        ("{not json", "metadata"),
    ]
    with TestClient(create_harness_app(harness)) as client:
        for metadata, expected_field in invalid_metadata_cases:
            response = _upload(
                client,
                content=b"Synthetic operations content.",
                metadata=metadata,
            )
            error = _assert_error(response, status_code=422, code="validation_failed")
            fields = {detail["field"] for detail in error["error"]["details"]}
            assert any(field == expected_field for field in fields)
    assert harness.pending_version_ids == []
    assert harness.sources == {}


def test_upload_rejects_unsupported_media_type() -> None:
    harness = _upload_harness()
    with TestClient(create_harness_app(harness)) as client:
        response = _upload(
            client,
            content=b"synthetic binary",
            content_type="application/octet-stream",
            filename="synthetic.bin",
        )

    _assert_error(response, status_code=415, code="unsupported_media_type")
    assert harness.pending_version_ids == []


def test_upload_rejects_empty_invalid_utf8_and_malformed_pdf_files() -> None:
    harness = _upload_harness()
    cases: list[tuple[bytes, str, str]] = [
        (b"", "text/plain", "synthetic.txt"),
        (b"\xff\xfe\xfd", "text/plain", "synthetic.txt"),
        (b"   \n\t", "text/plain", "synthetic.txt"),
        (b"not a pdf", "application/pdf", "synthetic.pdf"),
    ]
    with TestClient(create_harness_app(harness)) as client:
        for content, content_type, filename in cases:
            response = _upload(
                client,
                content=content,
                content_type=content_type,
                filename=filename,
            )
            error = _assert_error(response, status_code=422, code="validation_failed")
            fields = {detail["field"] for detail in error["error"]["details"]}
            assert "file" in fields
    assert harness.pending_version_ids == []
    assert harness.sources == {}


def test_upload_rejects_oversized_file() -> None:
    harness = _upload_harness(max_upload_bytes=10)
    with TestClient(create_harness_app(harness)) as client:
        response = _upload(client, content=b"x" * 11)

    _assert_error(response, status_code=413, code="payload_too_large")
    assert harness.pending_version_ids == []


@pytest.mark.parametrize(
    ("content", "document_format", "filename", "expected_code"),
    [
        (b"", DocumentFormat.TEXT, "synthetic.txt", "empty_document"),
        (b" \n\t", DocumentFormat.TEXT, "synthetic.txt", "empty_document"),
        (b"\xff\xfe", DocumentFormat.TEXT, "synthetic.txt", "malformed_document"),
        (b"not a pdf", DocumentFormat.PDF, "synthetic.pdf", "malformed_document"),
    ],
)
def test_ingestion_marks_invalid_documents_failed_without_indexing(
    content: bytes,
    document_format: DocumentFormat,
    filename: str,
    expected_code: str,
) -> None:
    components = make_components()
    document, version = make_stored_document(
        content=content,
        document_format=document_format,
        original_filename=filename,
    )

    outcome = asyncio.run(ingest_document(components, document, version, content))

    assert outcome.status is DocumentStatus.FAILED
    assert outcome.failure is not None
    assert outcome.failure.code == expected_code
    assert outcome.chunk_ids == ()
    assert components.search.indexed_chunks == ()
    stored = asyncio.run(components.repository.get_version(version.version_id))
    assert stored is not None
    assert stored.status is DocumentStatus.FAILED
    assert stored.failure == outcome.failure


def test_valid_text_upload_persists_metadata_and_queues_processing() -> None:
    harness = _upload_harness()
    with TestClient(create_harness_app(harness)) as client:
        response = _upload(client, content=b"Synthetic operations content.")

    assert response.status_code == 202
    payload = response.json()
    assert payload["status"] == "stored"
    assert payload["version"] == 1
    assert payload["document_id"]
    assert payload["version_id"]
    assert harness.pending_version_ids == [payload["version_id"]]
    assert harness.sources[payload["version_id"]] == b"Synthetic operations content."
