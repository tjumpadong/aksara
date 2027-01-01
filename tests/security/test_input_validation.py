from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aksara.api.auth import JwtUserContextResolver
from aksara.api.schemas import QuestionRequest
from aksara.config import Settings
from aksara.domain.errors import (
    EmptyDocumentError,
    MalformedDocumentError,
    UnsupportedDocumentFormatError,
)
from aksara.domain.models import UserContext
from aksara.ingestion.errors import (
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    UploadValidationError,
)
from aksara.ingestion.intake import validate_original_filename, validate_submission
from aksara.main import create_app
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.api_harness import WorkflowHarness, create_harness_app
from tests.security.support import (
    FakeJwksFetcher,
    TokenFactory,
    generate_jwt_keys,
)
from tests.support.builders import make_metadata
from tests.support.chunker import ReferenceTextChunker
from tests.support.fixtures import fixture_path

ISSUER = "https://issuer.aksara.test"
AUDIENCE = "aksara-api"

VALID_METADATA = {
    "title": "Synthetic Operations Notice",
    "owner": "operations-policy-owner",
    "department": "operations",
    "classification": "Internal",
    "language": "en",
    "effective_from": "2026-01-01",
    "effective_to": None,
    "source_reference": "synthetic-security-upload-001",
}


@pytest.mark.parametrize(
    "filename",
    [
        "../secret.txt",
        "..\\secret.txt",
        "/etc/passwd",
        "C:\\Windows\\system.txt",
        "nested/path/policy.txt",
        "nested\\path\\policy.txt",
        "policy\x00.txt",
        "policy\n.txt",
        "..",
        ".",
        ".hidden.txt",
        "trailing.",
        "CON",
        "NUL.txt",
        "   ",
        "a" * 513,
    ],
)
def test_upload_validation_rejects_unsafe_filenames(filename: str) -> None:
    with pytest.raises(UploadValidationError):
        validate_submission(
            metadata=make_metadata(),
            filename=filename,
            media_type="text/plain",
            content=b"Synthetic policy content.",
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("policy.txt", "policy.txt"),
        (" policy.txt ", "policy.txt"),
        ("thai-policy-2569.txt", "thai-policy-2569.txt"),
        ("นโยบายการลา.txt", "นโยบายการลา.txt"),
    ],
)
def test_upload_validation_accepts_safe_filenames(raw: str, expected: str) -> None:
    assert validate_original_filename(raw) == expected
    upload = validate_submission(
        metadata=make_metadata(),
        filename=raw,
        media_type="text/plain",
        content=b"Synthetic policy content.",
    )
    assert upload.original_filename == expected


def test_upload_validation_enforces_media_type_and_size_boundaries() -> None:
    metadata = make_metadata()
    with pytest.raises(UnsupportedMediaTypeError):
        validate_submission(
            metadata=metadata,
            filename="policy.bin",
            media_type="application/octet-stream",
            content=b"binary",
        )
    with pytest.raises(UnsupportedMediaTypeError):
        validate_submission(
            metadata=metadata,
            filename="policy.docx",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            content=b"zip",
        )

    exact_limit = validate_submission(
        metadata=metadata,
        filename="policy.txt",
        media_type="text/plain",
        content=b"0123456789",
        max_upload_bytes=10,
    )
    assert exact_limit.size_bytes == 10
    with pytest.raises(PayloadTooLargeError):
        validate_submission(
            metadata=metadata,
            filename="policy.txt",
            media_type="text/plain",
            content=b"0123456789X",
            max_upload_bytes=10,
        )


@pytest.mark.parametrize(
    ("content", "media_type", "error_type"),
    [
        (b"", "text/plain", EmptyDocumentError),
        (b" \n\t", "text/plain", EmptyDocumentError),
        (b"\xff\xfe", "text/plain", MalformedDocumentError),
        (b"not a pdf", "application/pdf", MalformedDocumentError),
        (
            b"%PDF-1.4\n<script>alert(1)</script>\n%%EOF",
            "application/pdf",
            MalformedDocumentError,
        ),
        (
            b"%PDF-1.4\n1 0 obj\n<< /Type /Pages /Count 1 >>\nendobj\n"
            b"2 0 obj\n<< /Type /Page >>\nendobj\n"
            b"trailer\n<< /Root 1 0 R /Encrypt 3 0 R >>\n%%EOF",
            "application/pdf",
            UnsupportedDocumentFormatError,
        ),
    ],
)
def test_upload_validation_rejects_malformed_or_active_content(
    content: bytes,
    media_type: str,
    error_type: type[Exception],
) -> None:
    with pytest.raises(error_type):
        validate_submission(
            metadata=make_metadata(),
            filename="policy.pdf" if media_type == "application/pdf" else "policy.txt",
            media_type=media_type,
            content=content,
        )


def test_upload_validation_accepts_real_pdf_fixture() -> None:
    content = fixture_path("documents/english_policy.pdf").read_bytes()
    upload = validate_submission(
        metadata=make_metadata(),
        filename="english-policy.pdf",
        media_type="application/pdf",
        content=content,
    )
    assert upload.size_bytes == len(content)


def _harness(max_upload_bytes: int = 26_214_400) -> WorkflowHarness:
    tokens = {
        "admin-token": UserContext(
            principal_id="admin-001",
            roles=frozenset({"knowledge_admin"}),
            department="operations",
        ),
        "employee-token": UserContext(
            principal_id="employee-001",
            roles=frozenset({"employee"}),
            department="operations",
        ),
    }
    return WorkflowHarness(
        repository=MockDocumentRepository(),
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4),
        search=MockSearchProvider(),
        llm=MockLLMProvider(),
        tokens=tokens,
        max_upload_bytes=max_upload_bytes,
    )


@pytest.mark.parametrize(
    "filename",
    ["../evil.txt", "..\\evil.txt", "/etc/passwd", "trailing.", ".hidden.txt"],
)
def test_upload_endpoint_rejects_malicious_filenames_without_persisting(
    filename: str,
) -> None:
    harness = _harness()
    with TestClient(create_harness_app(harness)) as client:
        response = client.post(
            "/api/v1/documents",
            files={"file": (filename, b"Synthetic operations content.", "text/plain")},
            data={"metadata": json.dumps(VALID_METADATA)},
            headers={"Authorization": "Bearer admin-token"},
        )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_failed"
    assert body["error"]["details"][0]["field"] == "file"
    assert "invalid" in body["error"]["details"][0]["message"].lower()
    assert harness.pending_version_ids == []
    assert harness.sources == {}


def test_upload_endpoint_rejects_invalid_type_size_and_content_without_persisting() -> None:
    harness = _harness(max_upload_bytes=10)
    cases: list[tuple[dict[str, Any], int]] = [
        ({"content": b"x" * 11, "content_type": "text/plain"}, 413),
        ({"content": b"hello", "content_type": "application/octet-stream"}, 415),
        ({"content": b"", "content_type": "text/plain"}, 422),
        ({"content": b"\xff\xfe", "content_type": "text/plain"}, 422),
        ({"content": b"not a pdf", "content_type": "application/pdf"}, 422),
    ]
    with TestClient(create_harness_app(harness)) as client:
        for case, expected_status in cases:
            response = client.post(
                "/api/v1/documents",
                files={
                    "file": (
                        "synthetic.pdf"
                        if case["content_type"] == "application/pdf"
                        else "synthetic.txt",
                        case["content"],
                        case["content_type"],
                    )
                },
                data={"metadata": json.dumps(VALID_METADATA)},
                headers={"Authorization": "Bearer admin-token"},
            )
            assert response.status_code == expected_status
            assert "error" in response.json()
    assert harness.pending_version_ids == []
    assert harness.sources == {}


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "   "},
        {"question": "\u0000"},
        {"question": "line\nbreak"},
        {"question": "x" * 2001},
        {"question": 123},
        {"question": "Valid question", "department": "finance"},
    ],
)
def test_question_request_validation_rejects_malformed_queries(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        QuestionRequest.model_validate(payload)


def _validation_app() -> tuple[TestClient, str]:
    keys = generate_jwt_keys()
    factory = TokenFactory(keys=keys, issuer=ISSUER, audience=AUDIENCE)
    fetcher = FakeJwksFetcher(issuer=ISSUER)
    fetcher.add(keys)

    resolver = JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        http_fetcher=fetcher,
    )
    settings = Settings(
        _env_file=None,
        app_env="test",
        auth_issuer=ISSUER,
        auth_audience=AUDIENCE,
    )
    app = create_app(settings, user_context_resolver=resolver)
    return TestClient(app), factory.token()


def test_question_api_validation_errors_do_not_echo_input() -> None:
    client, token = _validation_app()
    canary = "CANARY-QUERY-CONTENT-" + "x" * 2000
    with client:
        invalid = client.post(
            "/api/v1/questions",
            json={"question": canary},
            headers={"Authorization": f"Bearer {token}"},
        )
        whitespace = client.post(
            "/api/v1/questions",
            json={"question": "   "},
            headers={"Authorization": f"Bearer {token}"},
        )
        malformed = client.post(
            "/api/v1/questions",
            content='{"question": ',
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )

    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_failed"
    assert "CANARY-QUERY-CONTENT" not in invalid.text
    assert whitespace.status_code == 422
    assert whitespace.json()["error"]["code"] == "validation_failed"
    assert malformed.status_code == 400
    assert malformed.json()["error"]["code"] == "invalid_request"
