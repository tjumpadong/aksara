from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient

from aksara.api.auth import JwtUserContextResolver
from aksara.config import Settings
from aksara.domain.enums import Classification, DocumentStatus
from aksara.domain.errors import DocumentRepositoryError
from aksara.domain.models import UserContext
from aksara.generation.config import today_in_timezone
from aksara.main import create_app
from tests.fakes.llm import MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.security.support import FakeJwksFetcher, JwtKeys, TokenFactory, generate_jwt_keys
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
)
from tests.support.rag import build_service

ISSUER = "https://issuer.aksara.test"
AUDIENCE = "aksara-api"


def _seed_document(
    repository: MockDocumentRepository,
    *,
    document_id: str,
    version_id: str,
    department: str,
    classification: Classification,
    title: str,
    text: str,
    effective_from: date | None = None,
    effective_to: date | None = None,
) -> Any:
    metadata_kwargs: dict[str, Any] = {}
    if effective_from is not None:
        metadata_kwargs["effective_from"] = effective_from
    if effective_to is not None:
        metadata_kwargs["effective_to"] = effective_to
    metadata = make_metadata(
        title=title,
        department=department,
        classification=classification,
        **metadata_kwargs,
    )
    version = make_document_version(
        document_id=document_id,
        version_id=version_id,
        metadata=metadata,
        status=DocumentStatus.ACTIVE,
        content=text.encode("utf-8"),
    )
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id=f"chk-{document_id}-001",
        document_id=document_id,
        version_id=version_id,
        text=text,
    )
    return make_search_result(chunk=chunk, metadata=metadata, rank=1)


def _resolver(keys: JwtKeys) -> JwtUserContextResolver:
    fetcher = FakeJwksFetcher(issuer=ISSUER)
    fetcher.add(keys)
    return JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        http_fetcher=fetcher,
    )


def _status_app(
    repository: MockDocumentRepository | None,
) -> tuple[TestClient, TokenFactory]:
    keys = generate_jwt_keys()
    factory = TokenFactory(keys=keys, issuer=ISSUER, audience=AUDIENCE)
    app = create_app(
        Settings(
            _env_file=None,
            app_env="test",
            auth_issuer=ISSUER,
            auth_audience=AUDIENCE,
        ),
        user_context_resolver=_resolver(keys),
        document_repository=repository,
    )
    return TestClient(app), factory


def test_document_status_enforces_read_matrix_and_hides_restricted_existence() -> None:
    repository = MockDocumentRepository()
    _seed_document(
        repository,
        document_id="doc-authz-internal",
        version_id="ver-authz-internal-1",
        department="operations",
        classification=Classification.INTERNAL,
        title="Internal Operations Notice",
        text="Synthetic internal operations notice.",
    )
    _seed_document(
        repository,
        document_id="doc-authz-finance",
        version_id="ver-authz-finance-1",
        department="finance",
        classification=Classification.CONFIDENTIAL,
        title="Confidential Finance Policy",
        text="Synthetic finance policy content.",
    )
    _seed_document(
        repository,
        document_id="doc-authz-restricted",
        version_id="ver-authz-restricted-1",
        department="human-resources",
        classification=Classification.RESTRICTED,
        title="Restricted HR Investigation Policy",
        text="Synthetic restricted HR content.",
    )
    client, factory = _status_app(repository)

    def headers(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    ops_token = factory.token(roles=["employee"], department="operations")
    finance_token = factory.token(roles=["employee"], department="finance")
    hr_restricted_token = factory.token(
        roles=["employee", "restricted_reader"],
        department="human-resources",
    )
    hr_plain_token = factory.token(roles=["employee"], department="human-resources")

    with client:
        cross_user = client.get(
            "/api/v1/documents/doc-authz-restricted",
            headers={
                **headers(ops_token),
                "X-User-Department": "human-resources",
                "X-User-Roles": "employee restricted_reader",
            },
        )
        restricted_without_grant = client.get(
            "/api/v1/documents/doc-authz-restricted",
            headers=headers(hr_plain_token),
        )
        restricted_allowed = client.get(
            "/api/v1/documents/doc-authz-restricted",
            headers=headers(hr_restricted_token),
        )
        internal_allowed = client.get(
            "/api/v1/documents/doc-authz-internal",
            headers=headers(ops_token),
        )
        finance_cross_user = client.get(
            "/api/v1/documents/doc-authz-finance",
            headers=headers(ops_token),
        )
        finance_allowed = client.get(
            "/api/v1/documents/doc-authz-finance",
            headers=headers(finance_token),
        )
        missing = client.get(
            "/api/v1/documents/doc-does-not-exist",
            headers=headers(ops_token),
        )

    for denied, secret in (
        (cross_user, "Restricted HR Investigation Policy"),
        (restricted_without_grant, "Restricted HR Investigation Policy"),
        (finance_cross_user, "Confidential Finance Policy"),
        (missing, "doc-does-not-exist"),
    ):
        assert denied.status_code == 404
        assert denied.json()["error"]["code"] == "not_found"
        assert secret not in denied.text
        assert "Synthetic" not in denied.text
    assert restricted_allowed.status_code == 200
    assert restricted_allowed.json()["metadata"]["title"] == "Restricted HR Investigation Policy"
    assert internal_allowed.status_code == 200
    assert finance_allowed.status_code == 200
    assert finance_allowed.json()["metadata"]["title"] == "Confidential Finance Policy"


def test_document_status_hides_documents_outside_effective_dates() -> None:
    repository = MockDocumentRepository()
    today = today_in_timezone("Asia/Bangkok")()
    future = today + timedelta(days=30)
    past = today - timedelta(days=30)
    _seed_document(
        repository,
        document_id="doc-authz-future",
        version_id="ver-authz-future-1",
        department="operations",
        classification=Classification.INTERNAL,
        title="Future Operations Notice",
        text="Synthetic future operations notice.",
        effective_from=future,
    )
    _seed_document(
        repository,
        document_id="doc-authz-expired",
        version_id="ver-authz-expired-1",
        department="operations",
        classification=Classification.INTERNAL,
        title="Expired Operations Notice",
        text="Synthetic expired operations notice.",
        effective_from=past,
        effective_to=past,
    )
    client, factory = _status_app(repository)
    headers = {
        "Authorization": f"Bearer {factory.token(roles=['employee'], department='operations')}"
    }

    with client:
        future_response = client.get("/api/v1/documents/doc-authz-future", headers=headers)
        expired_response = client.get("/api/v1/documents/doc-authz-expired", headers=headers)

    for response, title in (
        (future_response, "Future Operations Notice"),
        (expired_response, "Expired Operations Notice"),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
        assert title not in response.text


def test_document_status_requires_query_role_and_repository() -> None:
    repository = MockDocumentRepository()
    _seed_document(
        repository,
        document_id="doc-authz-internal",
        version_id="ver-authz-internal-1",
        department="operations",
        classification=Classification.INTERNAL,
        title="Internal Operations Notice",
        text="Synthetic internal operations notice.",
    )
    client, factory = _status_app(repository)
    no_role_token = factory.token(roles=["platform_operator"], department="operations")
    too_long_id = "d" * 129

    with client:
        no_role = client.get(
            "/api/v1/documents/doc-authz-internal",
            headers={"Authorization": f"Bearer {no_role_token}"},
        )
        malformed_id = client.get(
            f"/api/v1/documents/{too_long_id}",
            headers={"Authorization": f"Bearer {factory.token()}"},
        )

    assert no_role.status_code == 403
    assert no_role.json()["error"]["code"] == "forbidden"
    assert "Internal Operations Notice" not in no_role.text
    assert malformed_id.status_code == 422
    assert malformed_id.json()["error"]["code"] == "validation_failed"

    missing_repo_client, missing_factory = _status_app(None)
    with missing_repo_client:
        unavailable = missing_repo_client.get(
            "/api/v1/documents/doc-authz-internal",
            headers={"Authorization": f"Bearer {missing_factory.token()}"},
        )
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "dependency_unavailable"


def test_document_status_maps_repository_failure_without_leaking_details() -> None:
    repository = MockDocumentRepository(
        fail_with=DocumentRepositoryError("canary-repository-connection-secret")
    )
    client, factory = _status_app(repository)

    with client:
        response = client.get(
            "/api/v1/documents/doc-authz-internal",
            headers={"Authorization": f"Bearer {factory.token()}"},
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"
    assert "canary" not in response.text
    assert "secret" not in response.text


def test_question_api_filters_unauthorized_search_results_before_llm_context() -> None:
    repository = MockDocumentRepository()
    allowed = _seed_document(
        repository,
        document_id="doc-authz-allowed",
        version_id="ver-authz-allowed-1",
        department="operations",
        classification=Classification.INTERNAL,
        title="Allowed Operations Procedure",
        text="Inspect the pressure valve before restarting the pump.",
    )
    allowed = allowed.model_copy(update={"rank": 2})
    leaked = _seed_document(
        repository,
        document_id="doc-authz-restricted",
        version_id="ver-authz-restricted-1",
        department="human-resources",
        classification=Classification.RESTRICTED,
        title="Restricted HR Investigation Policy",
        text="RESTRICTED-CANARY-PROCEDURE disciplinary investigation details.",
    )
    leaked = leaked.model_copy(update={"rank": 1})
    llm = MockLLMProvider()
    service = build_service(
        search_provider=MockSearchProvider([leaked, allowed]),
        repository=repository,
        llm_provider=llm,
    )
    keys = generate_jwt_keys()
    factory = TokenFactory(keys=keys, issuer=ISSUER, audience=AUDIENCE)
    app = create_app(
        Settings(
            _env_file=None,
            app_env="test",
            auth_issuer=ISSUER,
            auth_audience=AUDIENCE,
        ),
        rag_service=service,
        user_context_resolver=_resolver(keys),
    )
    token = factory.token(roles=["employee"], department="operations")

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What should be inspected before restarting?"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["disposition"] == "answered"
    assert len(llm.requests) == 1
    prompt = llm.requests[0].messages[1].content
    assert "Inspect the pressure valve" in prompt
    assert "RESTRICTED-CANARY-PROCEDURE" not in prompt
    assert "Restricted HR Investigation Policy" not in prompt
    assert "RESTRICTED-CANARY-PROCEDURE" not in response.text
    assert len(body["citations"]) == 1
    assert body["citations"][0]["document_id"] == "doc-authz-allowed"
    assert body["citations"][0]["document_title"] == "Allowed Operations Procedure"


def test_question_api_rejects_identity_fields_in_request_body() -> None:
    keys = generate_jwt_keys()
    factory = TokenFactory(keys=keys, issuer=ISSUER, audience=AUDIENCE)
    app = create_app(
        Settings(
            _env_file=None,
            app_env="test",
            auth_issuer=ISSUER,
            auth_audience=AUDIENCE,
        ),
        user_context_resolver=_resolver(keys),
    )
    token = factory.token(roles=["employee"], department="operations")

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/questions",
            json={
                "question": "What should be inspected?",
                "department": "human-resources",
                "roles": ["restricted_reader"],
            },
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"
    assert "human-resources" not in response.text


def test_mismatched_retrieved_version_is_dropped_before_generation() -> None:
    repository = MockDocumentRepository()
    result = _seed_document(
        repository,
        document_id="doc-authz-allowed",
        version_id="ver-authz-allowed-1",
        department="operations",
        classification=Classification.INTERNAL,
        title="Allowed Operations Procedure",
        text="Inspect the pressure valve before restarting the pump.",
    )
    mismatched = result.model_copy(
        update={
            "chunk": result.chunk.model_copy(
                update={
                    "document_id": "doc-authz-other",
                    "version_id": "ver-authz-allowed-1",
                }
            )
        }
    )
    llm = MockLLMProvider()
    service = build_service(
        search_provider=MockSearchProvider([mismatched]),
        repository=repository,
        llm_provider=llm,
    )

    outcome = asyncio.run(
        service.answer_question(
            "What should be inspected?",
            UserContext(
                principal_id="user-synthetic-001",
                roles=frozenset({"employee"}),
                groups=frozenset(),
                department="operations",
            ),
        )
    )

    assert outcome.answer.disposition.value == "abstained"
    assert outcome.answer.citations == []
    assert llm.requests == []


def test_missing_authorization_header_fails_before_repository_or_service() -> None:
    keys = generate_jwt_keys()
    app = create_app(
        Settings(
            _env_file=None,
            app_env="test",
            auth_issuer=ISSUER,
            auth_audience=AUDIENCE,
        ),
        user_context_resolver=_resolver(keys),
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/documents/any-document")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
