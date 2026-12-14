import re

from fastapi.testclient import TestClient

from aksara.config import Settings
from aksara.main import create_app

GENERATED_ID = re.compile(r"[0-9a-f]{32}")


def build_client() -> TestClient:
    return TestClient(create_app(Settings(_env_file=None, app_env="test")))


def test_request_id_is_generated_when_absent() -> None:
    with build_client() as client:
        response = client.get("/health")

    assert GENERATED_ID.fullmatch(response.headers["X-Request-ID"])


def test_valid_request_id_is_echoed() -> None:
    with build_client() as client:
        response = client.get("/health", headers={"X-Request-ID": "trace-123.abc"})

    assert response.headers["X-Request-ID"] == "trace-123.abc"


def test_invalid_request_id_is_replaced() -> None:
    with build_client() as client:
        response = client.get("/health", headers={"X-Request-ID": "not valid!"})

    assert response.headers["X-Request-ID"] != "not valid!"
    assert GENERATED_ID.fullmatch(response.headers["X-Request-ID"])


def test_overlong_request_id_is_replaced() -> None:
    with build_client() as client:
        response = client.get("/health", headers={"X-Request-ID": "a" * 129})

    assert GENERATED_ID.fullmatch(response.headers["X-Request-ID"])
