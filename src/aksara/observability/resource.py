"""OpenTelemetry resource identity for Aksara telemetry."""

from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_VERSION, Resource

from aksara import __version__
from aksara.config import Settings


def build_resource(settings: Settings) -> Resource:
    """Return the shared resource identity for traces and metrics."""
    return Resource.create(
        {
            SERVICE_NAME: settings.otel_service_name,
            SERVICE_VERSION: __version__,
            "deployment.environment.name": settings.app_env,
        }
    )
