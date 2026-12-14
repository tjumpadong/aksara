from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from aksara import __version__
from aksara.config import Settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    environment: str
    version: str


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
async def health(request: Request) -> HealthResponse:
    """Report process liveness and the identity of the running environment."""
    settings: Settings = request.app.state.settings
    return HealthResponse(
        service=settings.app_name,
        environment=settings.app_env,
        version=__version__,
    )
