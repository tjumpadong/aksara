import asyncio

import pytest
from fastapi.testclient import TestClient

from aksara.api.auth import AuthenticationError, AuthorizationError, UserContextResolver
from aksara.config import Settings
from aksara.domain.errors import (
    DocumentRepositoryError,
    LLMProviderError,
    SearchProviderError,
)
from aksara.domain.models import SearchResult, UserContext
from aksara.generation.config import RagConfig
from aksara.generation.service import RagService
from aksara.main import create_app
from tests.fakes.llm import MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.builders import make_search_result, make_user_context
from tests.support.rag import build_service, default_user, register_results

AUTH_HEADERS = {"Authorization": "Bearer valid-token"}


async def _valid_resolver(token: str) -> UserContext:
    if token == "valid-token":
        return default_user()
    raise AuthenticationError("invalid token")


def _client(
    service: RagService | None = None,
    resolver: UserContextResolver | None = _valid_resolver,
    *,
    raise_server_exceptions: bool = True,
) -> TestClient:
    app = create_app(
        Settings(_env_file=None, app_env="test"),
        rag_service=service,
        user_context_resolver=resolver,
    )
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


def _service_for(
    results: tuple[SearchResult, ...],
    *,
    provider: MockLLMProvider | None = None,
    config: RagConfig | None = None,
) -> RagService:
    repository = MockDocumentRepository()
    asyncio.run(register_results(repository, results))
    return build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider or MockLLMProvider(),
        config=config,
    )


def test_question_endpoint_returns_answer_with_validated_citations(
    sample_results: tuple[SearchResult, ...],
) -> None:
    service = _service_for(sample_results)
    headers = {**AUTH_HEADERS, "X-Request-ID": "req-api-1"}

    with _client(service) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What should be inspected?"},
            headers=headers,
        )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-api-1"
    body = response.json()
    assert set(body) == {
        "text",
        "disposition",
        "citations",
        "language",
        "model_id",
        "prompt_version",
    }
    assert body["disposition"] == "answered"
    assert body["text"] == "Grounded response based on the provided evidence [C1]."
    assert body["language"] == "en"
    assert body["model_id"] == "fake-chat-v1"
    assert body["prompt_version"] == "rag-v1"
    assert len(body["citations"]) == 1
    citation = body["citations"][0]
    assert citation["citation_id"] == "C1"
    assert citation["chunk_id"] == sample_results[0].chunk.chunk_id
    assert citation["document_id"] == sample_results[0].chunk.document_id
    assert citation["document_title"] == sample_results[0].document_metadata.title
    assert "usage" not in body


def test_question_endpoint_supports_thai_question_language(
    sample_results: tuple[SearchResult, ...],
) -> None:
    service = _service_for(sample_results)

    with _client(service) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "ขั้นตอนการตรวจสอบวาล์วคืออะไร"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["language"] == "th"


@pytest.mark.parametrize(
    ("payload", "field", "field_code"),
    [
        ({}, "question", "missing"),
        ({"question": ""}, "question", "invalid_value"),
        ({"question": "x" * 2001}, "question", "too_long"),
        ({"question": 123}, "question", "invalid_type"),
        ({"question": "valid question", "unexpected": True}, "unexpected", "invalid_value"),
    ],
)
def test_question_request_validation_uses_error_envelope(
    payload: dict[str, object],
    field: str,
    field_code: str,
) -> None:
    headers = {**AUTH_HEADERS, "X-Request-ID": "req-validation"}

    with _client() as client:
        response = client.post("/api/v1/questions", json=payload, headers=headers)

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_failed"
    assert body["error"]["request_id"] == "req-validation"
    assert response.headers["X-Request-ID"] == "req-validation"
    assert body["error"]["details"][0]["field"] == field
    assert body["error"]["details"][0]["code"] == field_code
    assert "x" * 50 not in response.text


def test_malformed_json_body_returns_400_invalid_request() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/questions",
            content='{"question": ',
            headers={**AUTH_HEADERS, "Content-Type": "application/json"},
        )

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "invalid_request"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    assert body["error"]["details"] == []


def test_question_endpoint_requires_bearer_token() -> None:
    with _client() as client:
        response = client.post("/api/v1/questions", json={"question": "Question?"})

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthorized"


def test_question_endpoint_maps_resolver_authentication_failure() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers={"Authorization": "Bearer invalid-token"},
        )

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthorized"


def test_question_endpoint_maps_resolver_authorization_failure() -> None:
    async def denied_resolver(token: str) -> UserContext:
        raise AuthorizationError("denied")

    with _client(resolver=denied_resolver) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_question_endpoint_rejects_caller_without_query_role() -> None:
    async def no_role_resolver(token: str) -> UserContext:
        return make_user_context(roles=())

    with _client(resolver=no_role_resolver) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_question_endpoint_fails_closed_without_auth_resolver() -> None:
    with _client(resolver=None) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"


def test_question_endpoint_abstains_when_no_evidence_is_available() -> None:
    provider = MockLLMProvider()
    service = _service_for((), provider=provider)

    with _client(service) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What is not covered?"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    assert body["disposition"] == "abstained"
    assert body["citations"] == []
    assert body["language"] == "en"
    assert body["model_id"] == "azure-openai/chat"
    assert provider.requests == []


def test_question_endpoint_withholds_invalid_model_output_as_abstention() -> None:
    results = (make_search_result(),)
    provider = MockLLMProvider(response_text="CANARY-RAW-MODEL-OUTPUT")
    service = _service_for(results, provider=provider)

    with _client(service) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    assert body["disposition"] == "abstained"
    assert body["citations"] == []
    assert "CANARY-RAW-MODEL-OUTPUT" not in response.text


@pytest.mark.parametrize("failure_kind", ["search", "repository", "llm"])
def test_question_endpoint_maps_dependency_failures_to_503(
    failure_kind: str,
) -> None:
    results = (make_search_result(),)
    match failure_kind:
        case "search":
            service = build_service(
                search_provider=MockSearchProvider(
                    fail_with=SearchProviderError("canary-search-detail")
                ),
                repository=MockDocumentRepository(),
                llm_provider=MockLLMProvider(),
            )
        case "repository":
            service = build_service(
                search_provider=MockSearchProvider(results),
                repository=MockDocumentRepository(
                    fail_with=DocumentRepositoryError("canary-repository-detail")
                ),
                llm_provider=MockLLMProvider(),
            )
        case _:
            service = build_service(
                search_provider=MockSearchProvider(results),
                repository=_repository_with(results),
                llm_provider=MockLLMProvider(fail_with=LLMProviderError("canary-llm-detail")),
                config=RagConfig(llm_max_retries=0, llm_retry_base_seconds=0.0),
            )

    with _client(service) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "dependency_unavailable"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "canary" not in response.text
    assert body["error"]["details"] == []


def _repository_with(results: tuple[SearchResult, ...]) -> MockDocumentRepository:
    repository = MockDocumentRepository()
    asyncio.run(register_results(repository, results))
    return repository


def test_question_endpoint_returns_500_envelope_without_internal_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def broken_resolver(token: str) -> UserContext:
        raise RuntimeError("canary-internal-stack")

    with _client(resolver=broken_resolver, raise_server_exceptions=False) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "canary-internal-stack" not in response.text
    assert "Traceback" not in response.text
    assert "canary-internal-stack" not in caplog.text
