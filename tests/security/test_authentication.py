from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from aksara.api.auth import (
    AuthenticationError,
    AuthorizationError,
    JwtUserContextResolver,
    build_auth_config,
    build_user_context_resolver,
)
from aksara.config import ConfigurationError, Settings
from aksara.domain.enums import Classification
from aksara.domain.models import UserContext
from aksara.main import create_app
from aksara.telemetry import JsonLogFormatter
from tests.fakes.llm import MockLLMProvider
from tests.fakes.search import MockSearchProvider
from tests.security.support import (
    DROP,
    FakeClock,
    FakeJwksFetcher,
    JwtKeys,
    TokenFactory,
    generate_jwt_keys,
)
from tests.support.builders import (
    make_chunk,
    make_metadata,
    make_search_result,
)
from tests.support.rag import build_service, setup_repository

ISSUER = "https://issuer.aksara.test"
AUDIENCE = "aksara-api"


class _RecordHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self.setFormatter(JsonLogFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


@contextmanager
def _capture_audit_logs() -> Iterator[list[str]]:
    logger = logging.getLogger("aksara.audit")
    handler = _RecordHandler()
    logger.addHandler(handler)
    try:
        yield handler.lines
    finally:
        logger.removeHandler(handler)


@pytest.fixture(scope="module")
def keys() -> JwtKeys:
    return generate_jwt_keys()


@pytest.fixture
def factory(keys: JwtKeys) -> TokenFactory:
    return TokenFactory(keys=keys, issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture
def fetcher(keys: JwtKeys, factory: TokenFactory) -> FakeJwksFetcher:
    fake = FakeJwksFetcher(issuer=ISSUER)
    fake.add(keys)
    return fake


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def resolver(
    fetcher: FakeJwksFetcher,
    clock: FakeClock,
) -> JwtUserContextResolver:
    return JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        http_fetcher=fetcher,
        clock=clock,
    )


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _sample_result() -> Any:
    metadata = make_metadata(classification=Classification.INTERNAL)
    chunk = make_chunk(
        chunk_id="chk-sec-auth-001",
        document_id="doc-sec-auth-001",
        version_id="ver-sec-auth-001",
        text="Inspect the pressure valve before restarting the pump.",
    )
    return make_search_result(chunk=chunk, metadata=metadata)


def _app_with_real_resolver(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
) -> TestClient:
    async def noop_readiness() -> None:
        return None

    calls: list[str] = []

    def fake_default_fetch(url: str, timeout_seconds: float) -> dict[str, Any]:
        calls.append(url)
        if url.endswith("/.well-known/openid-configuration"):
            return {
                "issuer": ISSUER,
                "jwks_uri": f"{ISSUER}/.well-known/jwks.json",
            }
        if url == f"{ISSUER}/.well-known/jwks.json":
            return {"keys": [keys.public_jwk]}
        raise OSError("unexpected endpoint")

    monkeypatch.setattr("aksara.api.auth._default_fetch_json", fake_default_fetch)
    result = _sample_result()
    repository = setup_repository([result])
    service = build_service(
        search_provider=MockSearchProvider([result]),
        repository=repository,
        llm_provider=MockLLMProvider(),
    )
    settings = Settings(
        _env_file=None,
        app_env="test",
        auth_issuer=ISSUER,
        auth_audience=AUDIENCE,
    )
    return TestClient(
        create_app(
            settings,
            rag_service=service,
            document_repository=repository,
            readiness_check=noop_readiness,
        )
    )


def test_resolver_maps_verified_claims_and_ignores_extra_claims(
    resolver: JwtUserContextResolver,
    factory: TokenFactory,
) -> None:
    token = factory.token(
        sub="principal-123",
        roles=["employee", "restricted_reader"],
        groups=["restricted-readers"],
        department=" operations ",
        extra_claim="ignored",
    )

    context = asyncio.run(resolver(token))

    assert context == UserContext(
        principal_id="principal-123",
        roles=frozenset({"employee", "restricted_reader"}),
        groups=frozenset({"restricted-readers"}),
        department="operations",
    )


def test_resolver_maps_missing_optional_claims_to_empty_values(
    resolver: JwtUserContextResolver,
    factory: TokenFactory,
) -> None:
    token = factory.token(sub="principal-minimal", roles=DROP, groups=DROP, department=DROP)

    context = asyncio.run(resolver(token))

    assert context.roles == frozenset()
    assert context.groups == frozenset()
    assert context.department is None


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": 1},
        {"nbf": 4_102_444_800},
        {"aud": "wrong-audience"},
        {"iss": "https://wrong-issuer.test"},
        {"sub": ""},
        {"sub": DROP},
        {"sub": ["not-a-string"]},
        {"roles": 123},
        {"department": ["operations"]},
    ],
)
def test_resolver_rejects_invalid_tokens(
    resolver: JwtUserContextResolver,
    factory: TokenFactory,
    claims: dict[str, Any],
) -> None:
    token = factory.token(**claims)

    with pytest.raises(AuthenticationError) as error:
        asyncio.run(resolver(token))

    assert error.value.reason_code
    assert token not in str(error.value)


def test_resolver_rejects_invalid_signature(
    resolver: JwtUserContextResolver,
    factory: TokenFactory,
) -> None:
    other = TokenFactory(
        keys=generate_jwt_keys(kid="other-key"),
        issuer=ISSUER,
        audience=AUDIENCE,
    )
    token = other.token(kid="test-key-1")

    with pytest.raises(AuthenticationError) as error:
        asyncio.run(resolver(token))

    assert error.value.reason_code in {"invalid_signature", "unknown_signing_key"}


def test_resolver_rejects_alg_none_and_symmetric_algorithms(
    resolver: JwtUserContextResolver,
    factory: TokenFactory,
    keys: JwtKeys,
) -> None:
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "principal-123",
        "exp": 4_102_444_800,
    }
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(
        b"="
    )
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    unsigned = f"{header.decode()}.{payload.decode()}."
    hs256 = jwt.encode(
        claims,
        "symmetric-secret-key-at-least-32-bytes-long",
        algorithm="HS256",
    )

    for token in (unsigned, hs256):
        with pytest.raises(AuthenticationError) as error:
            asyncio.run(resolver(token))
        assert error.value.reason_code == "unsupported_algorithm"


@pytest.mark.parametrize(
    "overage",
    [
        {"_claim_names": {"groups": "src1"}},
        {"_claim_sources": {"src1": {"endpoint": "https://graph.test"}}},
        {"hasgroups": True},
    ],
)
def test_resolver_rejects_incomplete_identity_claims(
    resolver: JwtUserContextResolver,
    factory: TokenFactory,
    overage: dict[str, Any],
) -> None:
    token = factory.token(**overage)

    with pytest.raises(AuthorizationError) as error:
        asyncio.run(resolver(token))

    assert error.value.reason_code == "incomplete_identity_claims"


def test_resolver_supports_configured_claim_names(fetcher: FakeJwksFetcher) -> None:
    keys = generate_jwt_keys()
    fetcher.add(keys)
    factory = TokenFactory(keys=keys, issuer=ISSUER, audience=AUDIENCE)
    resolver = JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        principal_claim="oid",
        roles_claim="app_roles",
        groups_claim="app_groups",
        department_claim="dept",
        http_fetcher=fetcher,
    )
    token = factory.token(
        oid="oid-123",
        app_roles=["knowledge_admin"],
        app_groups=["restricted-readers"],
        dept="finance",
    )

    context = asyncio.run(resolver(token))

    assert context.principal_id == "oid-123"
    assert context.roles == frozenset({"knowledge_admin"})
    assert context.groups == frozenset({"restricted-readers"})
    assert context.department == "finance"


def test_resolver_caches_jwks_until_ttl_expires(
    fetcher: FakeJwksFetcher,
    clock: FakeClock,
    keys: JwtKeys,
    factory: TokenFactory,
) -> None:
    resolver = JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        http_fetcher=fetcher,
        clock=clock,
        jwks_cache_seconds=300,
    )

    asyncio.run(resolver(factory.token()))
    asyncio.run(resolver(factory.token()))
    assert len(fetcher.calls) == 2

    clock.advance(301)
    asyncio.run(resolver(factory.token()))
    assert len(fetcher.calls) == 3
    assert fetcher.calls[-1].endswith("/.well-known/jwks.json")


def test_resolver_refreshes_for_key_rotation_and_throttles_unknown_kid(
    fetcher: FakeJwksFetcher,
    clock: FakeClock,
    factory: TokenFactory,
) -> None:
    resolver = JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        http_fetcher=fetcher,
        clock=clock,
    )
    asyncio.run(resolver(factory.token()))
    initial_calls = len(fetcher.calls)

    rotated_keys = generate_jwt_keys(kid="rotated-key-2")
    fetcher.add(rotated_keys)
    rotated_factory = TokenFactory(keys=rotated_keys, issuer=ISSUER, audience=AUDIENCE)
    asyncio.run(resolver(rotated_factory.token()))
    assert len(fetcher.calls) == initial_calls + 1

    ghost_calls = len(fetcher.calls)
    ghost_token = factory.token(kid="ghost-key")
    with pytest.raises(AuthenticationError):
        asyncio.run(resolver(ghost_token))
    assert len(fetcher.calls) == ghost_calls

    clock.advance(31)
    with pytest.raises(AuthenticationError):
        asyncio.run(resolver(ghost_token))
    assert len(fetcher.calls) == ghost_calls + 1
    with pytest.raises(AuthenticationError):
        asyncio.run(resolver(ghost_token))
    assert len(fetcher.calls) == ghost_calls + 1


def test_resolver_rotation_refresh_waits_for_in_flight_refresh() -> None:
    class BlockingFetcher(FakeJwksFetcher):
        def __init__(self) -> None:
            super().__init__(issuer=ISSUER)
            self.block = False
            self.refresh_started = asyncio.Event()
            self.release_refresh = asyncio.Event()

        async def __call__(self, url: str) -> Mapping[str, Any]:
            if self.block and url == self.jwks_uri:
                self.refresh_started.set()
                await self.release_refresh.wait()
            return await super().__call__(url)

    async def scenario() -> list[UserContext]:
        old_keys = generate_jwt_keys(kid="rotation-old")
        fetcher = BlockingFetcher()
        fetcher.add(old_keys)
        rotation_resolver = JwtUserContextResolver(
            issuer=ISSUER,
            audience=AUDIENCE,
            http_fetcher=fetcher,
            clock=FakeClock(),
        )
        await rotation_resolver(
            TokenFactory(keys=old_keys, issuer=ISSUER, audience=AUDIENCE).token()
        )

        rotated_keys = generate_jwt_keys(kid="rotation-new")
        fetcher.add(rotated_keys)
        fetcher.block = True
        rotated_token = TokenFactory(
            keys=rotated_keys,
            issuer=ISSUER,
            audience=AUDIENCE,
        ).token()
        first = asyncio.create_task(rotation_resolver(rotated_token))
        await asyncio.wait_for(fetcher.refresh_started.wait(), timeout=1)
        second = asyncio.create_task(rotation_resolver(rotated_token))
        await asyncio.sleep(0)
        fetcher.release_refresh.set()
        return list(await asyncio.wait_for(asyncio.gather(first, second), timeout=1))

    contexts = asyncio.run(scenario())

    assert [context.principal_id for context in contexts] == [
        "user-synthetic-001",
        "user-synthetic-001",
    ]


def test_resolver_fails_closed_when_jwks_unavailable(
    fetcher: FakeJwksFetcher,
    clock: FakeClock,
    keys: JwtKeys,
    factory: TokenFactory,
) -> None:
    resolver = JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        http_fetcher=fetcher,
        clock=clock,
    )
    asyncio.run(resolver(factory.token()))
    clock.advance(301)
    fetcher.fail = True

    with pytest.raises(AuthenticationError) as error:
        asyncio.run(resolver(factory.token()))

    assert error.value.reason_code == "jwks_unavailable"


def test_resolver_rejects_insecure_metadata_urls(fetcher: FakeJwksFetcher) -> None:
    with pytest.raises(AuthenticationError):
        JwtUserContextResolver(
            issuer=ISSUER,
            audience=AUDIENCE,
            jwks_url="http://metadata.aksara.test/keys",
            http_fetcher=fetcher,
        )
    allowed = JwtUserContextResolver(
        issuer=ISSUER,
        audience=AUDIENCE,
        jwks_url="http://localhost:8080/keys",
        http_fetcher=fetcher,
    )
    assert allowed is not None


def test_auth_configuration_fails_closed_with_setting_names() -> None:
    assert build_user_context_resolver(Settings(_env_file=None, app_env="test")) is None
    with pytest.raises(ConfigurationError) as missing_issuer:
        build_auth_config(Settings(_env_file=None, app_env="test"))
    assert missing_issuer.value.setting == "AUTH_ISSUER"

    with pytest.raises(ConfigurationError) as missing_audience:
        build_user_context_resolver(
            Settings(
                _env_file=None,
                app_env="test",
                auth_issuer=ISSUER,
            )
        )
    assert missing_audience.value.setting == "AUTH_AUDIENCE"


def test_question_api_uses_production_jwt_resolver(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
    factory: TokenFactory,
) -> None:
    with _app_with_real_resolver(monkeypatch, keys) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected before restarting?"},
            headers=_auth_header(factory.token()),
        )

    assert response.status_code == 200
    assert response.json()["disposition"] == "answered"


def test_question_api_rejects_missing_invalid_and_expired_tokens(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
    factory: TokenFactory,
) -> None:
    expired = factory.token(exp=1)
    with _app_with_real_resolver(monkeypatch, keys) as client:
        missing = client.post("/api/v1/questions", json={"question": "Question?"})
        invalid = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=_auth_header("not-a-jwt"),
        )
        expired_response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=_auth_header(expired),
        )

    for response in (missing, invalid, expired_response):
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json()["error"]["code"] == "unauthorized"
        assert "not-a-jwt" not in response.text
        assert expired not in response.text


def test_unauthenticated_invalid_requests_return_401(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
) -> None:
    with _app_with_real_resolver(monkeypatch, keys) as client:
        invalid_question = client.post("/api/v1/questions", json={"question": "   "})
        malformed_json = client.post(
            "/api/v1/questions",
            content='{"question": ',
            headers={"Content-Type": "application/json"},
        )
        malformed_document_id = client.get("/api/v1/documents/" + "d" * 129)
        unauthenticated_ready = client.get("/ready")

    for response in (
        invalid_question,
        malformed_json,
        malformed_document_id,
        unauthenticated_ready,
    ):
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json()["error"]["code"] == "unauthorized"
        assert response.json()["error"]["details"] == []


def test_audit_events_identify_principal_and_action_without_token(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
    factory: TokenFactory,
) -> None:
    token = factory.token(sub="principal-audit-001")
    with (
        _app_with_real_resolver(monkeypatch, keys) as client,
        _capture_audit_logs() as lines,
    ):
        question = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected before restarting?"},
            headers=_auth_header(token),
        )
        status = client.get(
            "/api/v1/documents/doc-sec-auth-001",
            headers=_auth_header(token),
        )

    assert question.status_code == 200
    assert status.status_code == 200
    parsed = [json.loads(line) for line in lines]
    assert any(
        entry.get("event") == "audit.authentication_succeeded"
        and entry.get("principal_id") == "principal-audit-001"
        and entry.get("action") == "authenticate"
        for entry in parsed
    )
    assert any(
        entry.get("event") == "audit.authorization_allowed"
        and entry.get("principal_id") == "principal-audit-001"
        and entry.get("action") == "query"
        for entry in parsed
    )
    assert any(
        entry.get("event") == "audit.document_status_allowed"
        and entry.get("principal_id") == "principal-audit-001"
        and entry.get("action") == "document_status"
        for entry in parsed
    )
    assert all(token not in line for line in lines)


def test_overage_token_returns_forbidden_and_is_logged_without_token(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
    factory: TokenFactory,
) -> None:
    token = factory.token(_claim_names={"groups": "src1"})
    with _app_with_real_resolver(monkeypatch, keys) as client, _capture_audit_logs() as lines:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=_auth_header(token),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert token not in response.text
    assert any("incomplete_identity_claims" in line for line in lines)
    assert all(token not in line for line in lines)


def test_caller_without_query_role_is_forbidden(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
    factory: TokenFactory,
) -> None:
    token = factory.token(roles=["platform_operator"])
    with _app_with_real_resolver(monkeypatch, keys) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=_auth_header(token),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_only_health_is_anonymous_and_docs_routes_are_disabled(
    monkeypatch: pytest.MonkeyPatch,
    keys: JwtKeys,
) -> None:
    token = TokenFactory(keys=keys, issuer=ISSUER, audience=AUDIENCE).token()
    with _app_with_real_resolver(monkeypatch, keys) as client:
        health = client.get("/health")
        ready = client.get("/ready")
        question = client.post("/api/v1/questions", json={"question": "Question?"})
        status = client.get("/api/v1/documents/doc-sec-auth-001")
        openapi = client.get("/openapi.json")
        docs = client.get("/docs")
        redoc = client.get("/redoc")
        authorized = client.get("/ready", headers=_auth_header(token))

    assert health.status_code == 200
    for response in (ready, question, status):
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json()["error"]["code"] == "unauthorized"
    for response in (openapi, docs, redoc):
        assert response.status_code == 404
    assert authorized.status_code == 200


def test_unconfigured_auth_fails_closed_on_protected_routes() -> None:
    result = _sample_result()
    repository = setup_repository([result])
    service = build_service(
        search_provider=MockSearchProvider([result]),
        repository=repository,
        llm_provider=MockLLMProvider(),
    )
    app = create_app(
        Settings(_env_file=None, app_env="test"),
        rag_service=service,
        document_repository=repository,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "Question?"},
            headers=_auth_header("any-token"),
        )
        ready = client.get("/ready", headers=_auth_header("any-token"))

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"
    assert ready.status_code == 503
    assert ready.json()["error"]["code"] == "dependency_unavailable"
