from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from aksara import __version__
from aksara.api.health import router as health_router
from aksara.config import Settings, get_settings
from aksara.middleware import add_request_id
from aksara.telemetry import configure_logging, configure_tracing, instrument_app


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the ASGI application with configuration, logging, and telemetry."""
    app_settings = settings or get_settings()
    configure_logging(app_settings.log_level)
    configure_tracing(app_settings)

    app = FastAPI(title="Aksara API", version=__version__, lifespan=lifespan)
    app.state.settings = app_settings
    app.middleware("http")(add_request_id)
    app.include_router(health_router)
    instrument_app(app)
    return app


app = create_app()
