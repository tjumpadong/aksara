from collections.abc import Callable
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from aksara.api.errors import ErrorResponse
from aksara.api.schemas import QuestionRequest
from aksara.config import ConfigurationError, Settings
from aksara.domain.errors import (
    DocumentRepositoryError,
    DuplicateDocumentVersionError,
    MalformedDocumentError,
    UnsupportedDocumentFormatError,
)
from aksara.main import create_app


def build_client(route: Callable[..., Any]) -> TestClient:
    app = create_app(Settings(_env_file=None, app_env="test"))
    app.add_api_route("/trigger", route, methods=["POST"])
    return TestClient(app, raise_server_exceptions=False)


def build_question_client() -> TestClient:
    app = create_app(Settings(_env_file=None, app_env="test"))

    @app.post("/question")
    async def question(request: QuestionRequest) -> dict[str, str]:
        return {"question": request.question}

    return TestClient(app)


def assert_error_payload(
    response_json: dict[str, Any],
    *,
    status_code: int,
    code: str,
    request_id: str | None = None,
) -> None:
    payload = ErrorResponse.model_validate(response_json)
    assert payload.error.code == code
    assert payload.error.message
    if request_id is not None:
        assert payload.error.request_id == request_id
    assert status_code in {400, 401, 403, 404, 409, 413, 415, 422, 500, 503}


def test_repository_error_maps_to_dependency_unavailable() -> None:
    async def route() -> None:
        raise DocumentRepositoryError("simulated repository outage")

    with build_client(route) as client:
        response = client.post(
            "/trigger",
            headers={"X-Request-ID": "trace-repo-1"},
        )

    assert response.status_code == 503
    assert_error_payload(
        response.json(),
        status_code=503,
        code="dependency_unavailable",
        request_id="trace-repo-1",
    )
    assert response.headers["X-Request-ID"] == "trace-repo-1"


def test_duplicate_version_error_maps_to_conflict() -> None:
    async def route() -> None:
        raise DuplicateDocumentVersionError("simulated duplicate version")

    with build_client(route) as client:
        response = client.post("/trigger")

    assert response.status_code == 409
    assert_error_payload(
        response.json(),
        status_code=409,
        code="conflict",
        request_id=response.headers["X-Request-ID"],
    )


def test_unsupported_document_format_maps_to_media_type_error() -> None:
    async def route() -> None:
        raise UnsupportedDocumentFormatError("simulated unsupported format")

    with build_client(route) as client:
        response = client.post("/trigger")

    assert response.status_code == 415
    assert_error_payload(
        response.json(),
        status_code=415,
        code="unsupported_media_type",
        request_id=response.headers["X-Request-ID"],
    )


def test_malformed_document_maps_to_validation_failed() -> None:
    async def route() -> None:
        raise MalformedDocumentError("simulated malformed document")

    with build_client(route) as client:
        response = client.post("/trigger")

    assert response.status_code == 422
    assert_error_payload(
        response.json(),
        status_code=422,
        code="validation_failed",
        request_id=response.headers["X-Request-ID"],
    )


def test_configuration_error_maps_to_dependency_unavailable() -> None:
    async def route() -> None:
        raise ConfigurationError("DATABASE_URL")

    with build_client(route) as client:
        response = client.post("/trigger")

    assert response.status_code == 503
    assert_error_payload(
        response.json(),
        status_code=503,
        code="dependency_unavailable",
        request_id=response.headers["X-Request-ID"],
    )
    assert "DATABASE_URL" not in response.text


def test_unexpected_error_is_not_leaked() -> None:
    async def route() -> None:
        raise RuntimeError("internal detail should not reach the client")

    with build_client(route) as client:
        response = client.post("/trigger")

    assert response.status_code == 500
    payload = response.json()
    assert_error_payload(
        payload,
        status_code=500,
        code="internal_error",
        request_id=response.headers["X-Request-ID"],
    )
    assert "internal detail" not in response.text
    assert "RuntimeError" not in response.text


def test_unexpected_error_reuses_middleware_request_id() -> None:
    observed: list[str] = []

    async def route(request: Request) -> None:
        observed.append(request.state.request_id)
        raise RuntimeError("boom")

    with build_client(route) as client:
        response = client.post("/trigger")

    assert response.status_code == 500
    payload = ErrorResponse.model_validate(response.json())
    assert observed
    assert payload.error.request_id == observed[0]
    assert response.headers["X-Request-ID"] == observed[0]


def test_unknown_route_maps_to_not_found() -> None:
    with build_client(lambda: None) as client:
        response = client.get("/missing")

    assert response.status_code == 404
    assert_error_payload(
        response.json(),
        status_code=404,
        code="not_found",
        request_id=response.headers["X-Request-ID"],
    )


def test_blank_question_returns_field_validation_details() -> None:
    with build_question_client() as client:
        response = client.post("/question", json={"question": ""})

    assert response.status_code == 422
    payload = ErrorResponse.model_validate(response.json())
    assert payload.error.code == "validation_failed"
    assert payload.error.details
    assert payload.error.details[0].field == "question"
    assert payload.error.details[0].code
    assert payload.error.details[0].message


def test_unknown_question_field_returns_field_validation_details() -> None:
    with build_question_client() as client:
        response = client.post("/question", json={"question": "valid", "extra": True})

    assert response.status_code == 422
    payload = ErrorResponse.model_validate(response.json())
    assert payload.error.code == "validation_failed"
    assert any(detail.field == "extra" for detail in payload.error.details)


@pytest.mark.parametrize(
    ("exception", "status_code", "code"),
    [
        (DocumentRepositoryError("simulated"), 503, "dependency_unavailable"),
        (DuplicateDocumentVersionError("simulated"), 409, "conflict"),
        (MalformedDocumentError("simulated"), 422, "validation_failed"),
        (UnsupportedDocumentFormatError("simulated"), 415, "unsupported_media_type"),
    ],
)
def test_error_responses_never_include_exception_messages(
    exception: Exception,
    status_code: int,
    code: str,
) -> None:
    async def route() -> None:
        raise exception

    with build_client(route) as client:
        response = client.post("/trigger")

    assert response.status_code == status_code
    payload = ErrorResponse.model_validate(response.json())
    assert payload.error.code == code
    assert "simulated" not in response.text
