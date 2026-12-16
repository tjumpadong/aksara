from fastapi.testclient import TestClient

from aksara import __version__
from aksara.config import Settings
from aksara.main import create_app


def build_client() -> TestClient:
    return TestClient(create_app(Settings(_env_file=None, app_env="test")))


def test_health_reports_service_identity() -> None:
    with build_client() as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "aksara",
        "environment": "test",
        "version": __version__,
    }
