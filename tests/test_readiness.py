import asyncio

import pytest
from fastapi.testclient import TestClient

from aksara import __version__
from aksara.api.auth import UserContextResolver
from aksara.api.errors import ErrorResponse
from aksara.config import Settings
from aksara.domain.errors import DocumentRepositoryError
from aksara.domain.models import UserContext
from aksara.main import create_app
from aksara.readiness import ReadinessCheck, build_readiness_check
from tests.support.builders import make_user_context

AUTH_HEADERS = {"Authorization": "Bearer ready-token"}


async def _resolver(token: str) -> UserContext:
    if token != "ready-token":
        raise ValueError("unexpected token")
    return make_user_context(roles=("security_admin",))


def build_app(
    *,
    readiness_check: ReadinessCheck | None = None,
    resolver: UserContextResolver | None = _resolver,
) -> TestClient:
    return TestClient(
        create_app(
            Settings(_env_file=None, app_env="test"),
            readiness_check=readiness_check,
            user_context_resolver=resolver,
        )
    )


def test_ready_reports_service_identity_when_check_passes() -> None:
    async def ready_check() -> None:
        return None

    with build_app(readiness_check=ready_check) as client:
        response = client.get("/ready", headers=AUTH_HEADERS)

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "service": "aksara",
        "environment": "test",
        "version": __version__,
    }


def test_ready_requires_authentication() -> None:
    async def ready_check() -> None:
        return None

    with build_app(readiness_check=ready_check) as client:
        response = client.get("/ready")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthorized"


def test_ready_maps_repository_failure_to_dependency_unavailable() -> None:
    async def failing_check() -> None:
        raise DocumentRepositoryError("database is not reachable")

    with build_app(readiness_check=failing_check) as client:
        response = client.get(
            "/ready",
            headers={**AUTH_HEADERS, "X-Request-ID": "trace-ready-1"},
        )

    assert response.status_code == 503
    payload = ErrorResponse.model_validate(response.json())
    assert payload.error.code == "dependency_unavailable"
    assert payload.error.request_id == "trace-ready-1"
    assert response.headers["X-Request-ID"] == "trace-ready-1"
    assert "database" not in response.text


def test_ready_without_database_configuration_fails_closed() -> None:
    with build_app() as client:
        response = client.get("/ready", headers=AUTH_HEADERS)

    assert response.status_code == 503
    payload = ErrorResponse.model_validate(response.json())
    assert payload.error.code == "dependency_unavailable"


def test_ready_health_endpoints_remain_separate() -> None:
    async def ready_check() -> None:
        return None

    with build_app(readiness_check=ready_check) as client:
        health = client.get("/health")
        ready = client.get("/ready", headers=AUTH_HEADERS)

    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"


def test_default_readiness_check_pings_the_configured_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = "postgresql://aksara:local-secret@localhost:5432/aksara"
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=database_url,
    )
    pings: list[str] = []

    class FakeDatabase:
        def __init__(self, database_url: str) -> None:
            pings.append(database_url)

        async def ping(self) -> None:
            pings.append("pinged")

    monkeypatch.setattr("aksara.readiness.PostgresDatabase", FakeDatabase)

    check: ReadinessCheck = build_readiness_check(settings)

    async def run_check() -> None:
        await check()

    asyncio.run(run_check())

    assert pings == [database_url, "pinged"]
