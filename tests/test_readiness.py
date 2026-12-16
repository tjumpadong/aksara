import asyncio

import pytest
from fastapi.testclient import TestClient

from aksara import __version__
from aksara.api.errors import ErrorResponse
from aksara.config import Settings
from aksara.domain.errors import DocumentRepositoryError
from aksara.main import create_app
from aksara.readiness import ReadinessCheck, build_readiness_check


def test_ready_reports_service_identity_when_check_passes() -> None:
    async def ready_check() -> None:
        return None

    app = create_app(
        Settings(_env_file=None, app_env="test"),
        readiness_check=ready_check,
    )
    with TestClient(app) as client:
        response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "service": "aksara",
        "environment": "test",
        "version": __version__,
    }


def test_ready_maps_repository_failure_to_dependency_unavailable() -> None:
    async def failing_check() -> None:
        raise DocumentRepositoryError("database is not reachable")

    app = create_app(
        Settings(_env_file=None, app_env="test"),
        readiness_check=failing_check,
    )
    with TestClient(app) as client:
        response = client.get("/ready", headers={"X-Request-ID": "trace-ready-1"})

    assert response.status_code == 503
    payload = ErrorResponse.model_validate(response.json())
    assert payload.error.code == "dependency_unavailable"
    assert payload.error.request_id == "trace-ready-1"
    assert response.headers["X-Request-ID"] == "trace-ready-1"
    assert "database" not in response.text


def test_ready_without_database_configuration_fails_closed() -> None:
    app = create_app(Settings(_env_file=None, app_env="test"))
    with TestClient(app) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    payload = ErrorResponse.model_validate(response.json())
    assert payload.error.code == "dependency_unavailable"


def test_ready_health_endpoints_remain_separate() -> None:
    async def ready_check() -> None:
        return None

    app = create_app(
        Settings(_env_file=None, app_env="test"),
        readiness_check=ready_check,
    )
    with TestClient(app) as client:
        health = client.get("/health")
        ready = client.get("/ready")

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
