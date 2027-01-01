"""OpenTelemetry application metrics and exporter configuration."""

from collections.abc import Sequence

from opentelemetry import metrics as otel_metrics
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    MetricExporter,
    MetricReader,
    PeriodicExportingMetricReader,
)

from aksara.config import Settings
from aksara.observability.resource import build_resource

_METER = otel_metrics.get_meter("aksara")

_HTTP_REQUESTS = _METER.create_counter(
    "aksara.http.request.count",
    unit="1",
    description="HTTP requests by method, route, status code, and outcome.",
)
_HTTP_REQUEST_DURATION = _METER.create_histogram(
    "aksara.http.request.duration",
    unit="ms",
    description="HTTP request duration in milliseconds.",
)
_ERRORS = _METER.create_counter(
    "aksara.errors",
    unit="1",
    description="Application errors by stage and bounded error code.",
)
_RETRIES = _METER.create_counter(
    "aksara.retries",
    unit="1",
    description="Retry attempts by stage and bounded error code.",
)
_INGESTION_DURATION = _METER.create_histogram(
    "aksara.ingestion.duration",
    unit="ms",
    description="End-to-end document ingestion duration in milliseconds.",
)
_INGESTION_STAGE_DURATION = _METER.create_histogram(
    "aksara.ingestion.stage.duration",
    unit="ms",
    description="Document ingestion stage duration in milliseconds.",
)
_EMBEDDING_DURATION = _METER.create_histogram(
    "aksara.embedding.duration",
    unit="ms",
    description="Embedding generation duration in milliseconds.",
)
_RETRIEVAL_DURATION = _METER.create_histogram(
    "aksara.retrieval.duration",
    unit="ms",
    description="Retrieval duration in milliseconds.",
)
_RETRIEVAL_RESULTS = _METER.create_histogram(
    "aksara.retrieval.results",
    unit="1",
    description="Number of results returned by a retrieval request.",
)
_LLM_DURATION = _METER.create_histogram(
    "aksara.llm.duration",
    unit="ms",
    description="LLM generation duration in milliseconds, including retries.",
)
_LLM_TOKENS = _METER.create_counter(
    "aksara.llm.tokens",
    unit="1",
    description="LLM input and output token usage by model and kind.",
)
_LLM_ESTIMATED_COST = _METER.create_counter(
    "aksara.llm.estimated_cost",
    unit="USD",
    description="Estimated LLM spend in USD from configured token rates.",
)
_QUERY_OUTCOMES = _METER.create_counter(
    "aksara.query.outcomes",
    unit="1",
    description="Query outcomes by disposition and bounded reason code.",
)


def http_outcome(status_code: int) -> str:
    """Classify an HTTP status code into a bounded outcome label."""
    if status_code < 400:
        return "success"
    if status_code < 500:
        return "client_error"
    return "server_error"


def record_http_request(
    *,
    method: str,
    route: str,
    status_code: int,
    duration_ms: float,
) -> None:
    """Record request count and latency with bounded route labels."""
    outcome = http_outcome(status_code)
    _HTTP_REQUESTS.add(
        1,
        {
            "http.method": method,
            "http.route": route,
            "http.status_code": status_code,
            "outcome": outcome,
        },
    )
    _HTTP_REQUEST_DURATION.record(
        duration_ms,
        {"http.method": method, "http.route": route},
    )


def record_error(*, stage: str, error_code: str) -> None:
    """Record one error occurrence for the given stage and stable code."""
    _ERRORS.add(1, {"stage": stage, "error_code": error_code})


def record_retry(*, stage: str, error_code: str) -> None:
    """Record one scheduled retry for the given stage and stable code."""
    _RETRIES.add(1, {"stage": stage, "error_code": error_code})


def record_ingestion_duration(*, duration_ms: float, outcome: str) -> None:
    """Record end-to-end ingestion duration."""
    _INGESTION_DURATION.record(duration_ms, {"outcome": outcome})


def record_ingestion_stage(*, stage: str, duration_ms: float, outcome: str) -> None:
    """Record one ingestion stage duration."""
    _INGESTION_STAGE_DURATION.record(duration_ms, {"stage": stage, "outcome": outcome})


def record_embedding(*, duration_ms: float, model_id: str, outcome: str) -> None:
    """Record embedding generation duration."""
    _EMBEDDING_DURATION.record(duration_ms, {"model_id": model_id, "outcome": outcome})


def record_retrieval(*, duration_ms: float, result_count: int, outcome: str) -> None:
    """Record retrieval latency and returned result count."""
    attributes = {"outcome": outcome}
    _RETRIEVAL_DURATION.record(duration_ms, attributes)
    _RETRIEVAL_RESULTS.record(result_count, attributes)


def record_llm_duration(*, duration_ms: float, model_id: str, outcome: str) -> None:
    """Record LLM generation latency."""
    _LLM_DURATION.record(duration_ms, {"model_id": model_id, "outcome": outcome})


def record_llm_usage(
    *,
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    estimated_cost_usd: float | None,
) -> None:
    """Record token usage and, when pricing is configured, estimated cost."""
    if input_tokens > 0:
        _LLM_TOKENS.add(input_tokens, {"model_id": model_id, "kind": "input"})
    if output_tokens > 0:
        _LLM_TOKENS.add(output_tokens, {"model_id": model_id, "kind": "output"})
    if estimated_cost_usd is not None:
        _LLM_ESTIMATED_COST.add(estimated_cost_usd, {"model_id": model_id})


def record_query_outcome(*, disposition: str, reason_code: str | None) -> None:
    """Record a query outcome for disposition, abstention, and withholding rates."""
    _QUERY_OUTCOMES.add(
        1,
        {"disposition": disposition, "reason_code": reason_code or "none"},
    )


def build_meter_provider(
    settings: Settings,
    *,
    extra_readers: Sequence[MetricReader] = (),
) -> MeterProvider | None:
    """Build a meter provider when at least one metric reader is configured."""
    exporters: list[MetricExporter] = []
    if settings.otel_exporter_otlp_endpoint is not None:
        exporters.append(
            OTLPMetricExporter(
                endpoint=_metrics_endpoint(str(settings.otel_exporter_otlp_endpoint))
            )
        )
    if settings.observability_console_export:
        exporters.append(ConsoleMetricExporter())
    readers: list[MetricReader] = [
        PeriodicExportingMetricReader(
            exporter,
            export_interval_millis=settings.observability_metrics_interval_seconds * 1000,
        )
        for exporter in exporters
    ]
    readers.extend(extra_readers)
    if not readers:
        return None
    return MeterProvider(metric_readers=readers, resource=build_resource(settings))


def configure_metrics(settings: Settings) -> MeterProvider | None:
    """Export OpenTelemetry metrics to configured readers."""
    provider = build_meter_provider(settings)
    if provider is not None:
        otel_metrics.set_meter_provider(provider)
    return provider


def _metrics_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    for suffix in ("/v1/traces", "/v1/metrics"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return f"{base}/v1/metrics"
