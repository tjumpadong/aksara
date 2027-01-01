from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from aksara import __version__
from aksara.api.auth import UserContextResolver
from aksara.api.exception_handlers import register_exception_handlers
from aksara.api.health import router as health_router
from aksara.api.questions import router as questions_router
from aksara.config import Settings, get_settings
from aksara.generation.service import RagService
from aksara.middleware import add_request_id
from aksara.observability.logging import configure_logging
from aksara.observability.metrics import configure_metrics
from aksara.observability.tracing import configure_tracing, instrument_app
from aksara.readiness import ReadinessCheck, build_readiness_check


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield


def create_app(
    settings: Settings | None = None,
    *,
    readiness_check: ReadinessCheck | None = None,
    rag_service: RagService | None = None,
    user_context_resolver: UserContextResolver | None = None,
) -> FastAPI:
    """Build the ASGI application with configuration, logging, and telemetry."""
    app_settings = settings or get_settings()
    configure_logging(
        app_settings.log_level,
        service_name=app_settings.app_name,
        environment=app_settings.app_env,
    )
    configure_tracing(app_settings)
    configure_metrics(app_settings)

    app = FastAPI(title="Aksara API", version=__version__, lifespan=lifespan)
    app.state.settings = app_settings
    app.state.readiness_check = readiness_check or build_readiness_check(app_settings)
    app.state.rag_service = rag_service
    app.state.user_context_resolver = user_context_resolver
    app.middleware("http")(add_request_id)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(questions_router)
    instrument_app(app)
    return app


app = create_app()
