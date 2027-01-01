from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from aksara import __version__
from aksara.api.auth import (
    UserContextResolver,
    authenticate_protected_request,
    build_user_context_resolver,
)
from aksara.api.documents import router as documents_router
from aksara.api.exception_handlers import register_exception_handlers
from aksara.api.health import router as health_router
from aksara.api.questions import router as questions_router
from aksara.config import ConfigurationError, Settings, get_settings
from aksara.generation.service import RagService
from aksara.interfaces.repository import DocumentRepository
from aksara.middleware import add_request_id
from aksara.observability.logging import configure_logging
from aksara.observability.metrics import configure_metrics
from aksara.observability.tracing import configure_tracing, instrument_app
from aksara.readiness import ReadinessCheck, build_readiness_check
from aksara.repositories.postgres import create_document_repository


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield


def create_app(
    settings: Settings | None = None,
    *,
    readiness_check: ReadinessCheck | None = None,
    rag_service: RagService | None = None,
    user_context_resolver: UserContextResolver | None = None,
    document_repository: DocumentRepository | None = None,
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

    resolved_resolver = user_context_resolver
    if resolved_resolver is None:
        try:
            resolved_resolver = build_user_context_resolver(app_settings)
        except ConfigurationError:
            resolved_resolver = None

    resolved_repository = document_repository
    if resolved_repository is None and app_settings.database_url is not None:
        try:
            resolved_repository = create_document_repository(app_settings)
        except ConfigurationError:
            resolved_repository = None

    app = FastAPI(
        title="Aksara API",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = app_settings
    app.state.readiness_check = readiness_check or build_readiness_check(app_settings)
    app.state.rag_service = rag_service
    app.state.user_context_resolver = resolved_resolver
    app.state.document_repository = resolved_repository
    app.middleware("http")(authenticate_protected_request)
    app.middleware("http")(add_request_id)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(questions_router)
    app.include_router(documents_router)
    instrument_app(app)
    return app


app = create_app()
