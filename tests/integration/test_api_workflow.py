from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import UserContext
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.integration.api_harness import WorkflowHarness, create_harness_app
from tests.integration.factories import DEFAULT_DOCUMENT_CONTENT
from tests.integration.harness import DEFAULT_TODAY, InMemoryLexicalSearchProvider
from tests.support.chunker import ReferenceTextChunker

TOKENS: dict[str, UserContext] = {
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
    "operator-token": UserContext(
        principal_id="operator-001",
        roles=frozenset({"platform_operator"}),
        groups=frozenset(),
        department="operations",
    ),
}

UPLOAD_METADATA = {
    "title": "Fuel Valve Inspection Procedure",
    "owner": "operations-procedure-owner",
    "department": "operations",
    "classification": "Internal",
    "language": "en",
    "effective_from": "2026-01-01",
    "effective_to": None,
    "source_reference": "synthetic-api-workflow-001",
}


def _workflow_harness() -> WorkflowHarness:
    return WorkflowHarness(
        repository=MockDocumentRepository(),
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1"),
        search=InMemoryLexicalSearchProvider(today=DEFAULT_TODAY),
        llm=MockLLMProvider(mode=MockLLMMode.GROUNDED),
        tokens=TOKENS,
    )


def test_upload_process_status_and_question_api_workflow() -> None:
    harness = _workflow_harness()
    app = create_harness_app(harness)

    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/documents",
            files={
                "file": (
                    "synthetic-valve.txt",
                    DEFAULT_DOCUMENT_CONTENT.encode("utf-8"),
                    "text/plain",
                )
            },
            data={"metadata": json.dumps(UPLOAD_METADATA)},
            headers={
                "Authorization": "Bearer admin-token",
                "X-Request-ID": "workflow-upload-001",
            },
        )
        assert upload.status_code == 202
        assert upload.headers["X-Request-ID"] == "workflow-upload-001"
        upload_payload = upload.json()
        document_id = upload_payload["document_id"]
        version_id = upload_payload["version_id"]
        assert upload_payload["status"] == "stored"
        assert upload_payload["version"] == 1

        before = client.get(
            f"/api/v1/documents/{document_id}",
            headers={"Authorization": "Bearer employee-token"},
        )
        assert before.status_code == 200
        assert before.json()["latest_version"]["status"] == "stored"
        assert before.json()["metadata"]["title"] == UPLOAD_METADATA["title"]

        outcomes = asyncio.run(harness.process_pending())
        assert len(outcomes) == 1
        assert outcomes[0].version_id == version_id
        assert outcomes[0].status is DocumentStatus.ACTIVE

        after = client.get(
            f"/api/v1/documents/{document_id}",
            headers={"Authorization": "Bearer employee-token"},
        )
        assert after.status_code == 200
        after_payload = after.json()
        assert after_payload["latest_version"]["status"] == "active"
        assert after_payload["latest_version"]["indexed_at"] is not None

        question = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected before restarting the fuel line?"},
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "workflow-question-001",
            },
        )
        assert question.status_code == 200
        assert question.headers["X-Request-ID"] == "workflow-question-001"
        answer = question.json()
        assert answer["disposition"] == "answered"
        assert answer["language"] == "en"
        assert answer["prompt_version"] == "rag-v1"
        assert len(answer["citations"]) == 1
        citation = answer["citations"][0]
        assert citation["document_id"] == document_id
        assert citation["version_id"] == version_id
        assert citation["document_title"] == UPLOAD_METADATA["title"]
        capture = harness.capture_store["workflow-question-001"]
        assert capture.request_id == "workflow-question-001"
        assert capture.retrieved
        assert capture.retrieved[0].document_id == document_id
        assert capture.claims is not None


def test_question_api_validates_request_shape_and_auth_envelope() -> None:
    harness = _workflow_harness()
    app = create_harness_app(harness)

    with TestClient(app) as client:
        unknown_field = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected?", "extra": "value"},
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "workflow-validation-001",
            },
        )
        missing_question = client.post(
            "/api/v1/questions",
            json={},
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "workflow-validation-002",
            },
        )
        malformed = client.post(
            "/api/v1/questions",
            content=b"{not json",
            headers={
                "Authorization": "Bearer employee-token",
                "Content-Type": "application/json",
                "X-Request-ID": "workflow-validation-003",
            },
        )
        unauthenticated = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected?"},
            headers={"X-Request-ID": "workflow-auth-001"},
        )
        forbidden = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected?"},
            headers={
                "Authorization": "Bearer operator-token",
                "X-Request-ID": "workflow-auth-002",
            },
        )
        missing_document = client.get(
            "/api/v1/documents/doc-missing",
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "workflow-status-001",
            },
        )

    assert unknown_field.status_code == 422
    assert unknown_field.json()["error"]["code"] == "validation_failed"
    assert unknown_field.json()["error"]["request_id"] == "workflow-validation-001"
    assert unknown_field.json()["error"]["details"]
    assert missing_question.status_code == 422
    assert missing_question.json()["error"]["code"] == "validation_failed"
    assert malformed.status_code == 400
    assert malformed.json()["error"]["code"] == "invalid_request"
    assert malformed.json()["error"]["request_id"] == "workflow-validation-003"
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "unauthorized"
    assert unauthenticated.json()["error"]["request_id"] == "workflow-auth-001"
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden"
    assert forbidden.json()["error"]["request_id"] == "workflow-auth-002"
    assert missing_document.status_code == 404
    assert missing_document.json()["error"]["code"] == "not_found"
    assert missing_document.json()["error"]["request_id"] == "workflow-status-001"


def test_question_api_empty_retrieval_returns_200_abstained() -> None:
    harness = _workflow_harness()
    app = create_harness_app(harness)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What is the lunar colony relocation budget?"},
            headers={
                "Authorization": "Bearer employee-token",
                "X-Request-ID": "workflow-empty-001",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["disposition"] == "abstained"
    assert payload["citations"] == []
    assert payload["text"]
    assert response.headers["X-Request-ID"] == "workflow-empty-001"
