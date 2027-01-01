from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from aksara import __version__
from aksara.api.auth import authenticate_request
from aksara.config import Settings
from aksara.readiness import ReadinessCheck

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    environment: str
    version: str


class ReadinessResponse(BaseModel):
    status: Literal["ready"] = "ready"
    service: str
    environment: str
    version: str


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
async def health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    return HealthResponse(
        service=settings.app_name,
        environment=settings.app_env,
        version=__version__,
    )


@router.get("/ready", response_model=ReadinessResponse, summary="Readiness check")
async def ready(request: Request) -> ReadinessResponse:
    await authenticate_request(request)
    settings: Settings = request.app.state.settings
    readiness_check: ReadinessCheck = request.app.state.readiness_check
    await readiness_check()
    return ReadinessResponse(
        service=settings.app_name,
        environment=settings.app_env,
        version=__version__,
    )
