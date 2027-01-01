import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from aksara.config import Settings
from aksara.domain.errors import LLMProviderError
from aksara.domain.models import SearchResult, UserContext
from aksara.generation.config import RagConfig
from aksara.main import create_app
from aksara.observability import metrics as metrics_module
from aksara.observability import tracing as tracing_module
from aksara.observability.cost import LlmPricing
from aksara.observability.metrics import build_meter_provider
from aksara.observability.tracing import build_tracer_provider
from tests.fakes.llm import MockLLMProvider
from tests.fakes.search import MockSearchProvider
from tests.support.rag import answer_question, build_service, default_user, setup_repository
from tests.support.telemetry import (
    capture_logs,
    counter_total,
    formatted_logs,
    histogram_totals,
    json_logs,
    metric_data,
)


def _settings(
    *,
    otel_service_name: str = "aksara",
    observability_console_export: bool = False,
    observability_metrics_interval_seconds: float = 60.0,
) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        otel_service_name=otel_service_name,
        observability_console_export=observability_console_export,
        observability_metrics_interval_seconds=observability_metrics_interval_seconds,
    )


def test_llm_pricing_estimates_cost_and_handles_unconfigured_rates() -> None:
    unconfigured = LlmPricing()
    assert unconfigured.configured is False
    assert unconfigured.estimate_usd(input_tokens=1000, output_tokens=500) is None

    pricing = LlmPricing(
        input_cost_per_million_usd=1.5,
        output_cost_per_million_usd=6.0,
    )
    assert pricing.configured is True
    assert pricing.estimate_usd(input_tokens=1000, output_tokens=500) == 0.0045

    with pytest.raises(ValueError):
        LlmPricing(input_cost_per_million_usd=-1)
    with pytest.raises(ValueError):
        pricing.estimate_usd(input_tokens=-1, output_tokens=0)


def test_otlp_endpoint_helpers_normalize_signal_suffixes() -> None:
    base = "https://collector.example:4318"

    assert metrics_module._metrics_endpoint(f"{base}/v1/traces") == f"{base}/v1/metrics"
    assert metrics_module._metrics_endpoint(f"{base}/v1/metrics") == f"{base}/v1/metrics"
    assert metrics_module._metrics_endpoint(f"{base}/") == f"{base}/v1/metrics"
    assert tracing_module._trace_endpoint(f"{base}/v1/metrics") == f"{base}/v1/traces"
    assert tracing_module._trace_endpoint(f"{base}/v1/traces") == f"{base}/v1/traces"
    assert tracing_module._trace_endpoint(base) == f"{base}/v1/traces"


def test_provider_builders_require_an_exporter_and_set_resource_identity() -> None:
    disabled = _settings(otel_service_name="aksara-test")
    assert build_tracer_provider(disabled) is None
    assert build_meter_provider(disabled) is None

    span_exporter = InMemorySpanExporter()
    tracer_provider = build_tracer_provider(disabled, extra_exporters=[span_exporter])
    assert tracer_provider is not None
    with tracer_provider.get_tracer("aksara.test").start_as_current_span("builder.span") as span:
        span.set_attribute("http.url", "http://example.test/search?q=CANARY-QUERY")
        span.record_exception(RuntimeError("CANARY-EXCEPTION"))
    spans = span_exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].resource.attributes["service.name"] == "aksara-test"
    assert spans[0].resource.attributes["deployment.environment.name"] == "test"
    assert "CANARY" not in repr(
        (dict(spans[0].attributes or {}), spans[0].status.description, spans[0].events)
    )
    assert spans[0].attributes["http.url"] == "http://example.test/search"
    tracer_provider.shutdown()

    metric_reader = InMemoryMetricReader()
    meter_provider = build_meter_provider(disabled, extra_readers=[metric_reader])
    assert meter_provider is not None
    meter_provider.get_meter("aksara.test").create_counter("test.counter").add(1)
    data = metric_reader.get_metrics_data()
    assert data is not None
    resource = data.resource_metrics[0].resource
    assert resource.attributes["service.name"] == "aksara-test"
    assert resource.attributes["deployment.environment.name"] == "test"
    meter_provider.shutdown()

    console_settings = _settings(
        observability_console_export=True,
        observability_metrics_interval_seconds=5.0,
    )
    console_tracer = build_tracer_provider(console_settings)
    assert console_tracer is not None
    console_tracer.shutdown()
    console_meter = build_meter_provider(console_settings)
    assert console_meter is not None
    console_meter.shutdown()


def test_api_request_emits_structured_log_and_metrics_with_request_id() -> None:
    app = create_app(_settings())
    before_count = counter_total(
        "aksara.http.request.count",
        {
            "http.method": "GET",
            "http.route": "/health",
            "http.status_code": 200,
            "outcome": "success",
        },
    )
    before_duration_count, _ = histogram_totals(
        "aksara.http.request.duration",
        {"http.method": "GET", "http.route": "/health"},
    )
    with TestClient(app) as client, capture_logs() as records:
        response = client.get("/health", headers={"X-Request-ID": "obs-metric-1"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "obs-metric-1"
    completed = [item for item in json_logs(records) if item["message"] == "api.request.completed"]
    assert len(completed) == 1
    entry = completed[0]
    assert entry["event"] == "api.request.completed"
    assert entry["request_id"] == "obs-metric-1"
    assert entry["http_method"] == "GET"
    assert entry["http_route"] == "/health"
    assert entry["status_code"] == 200
    assert entry["outcome"] == "success"
    assert entry["duration_ms"] >= 0
    assert "trace_id" in entry
    assert entry["service"] == "aksara"

    attrs = {
        "http.method": "GET",
        "http.route": "/health",
        "http.status_code": 200,
        "outcome": "success",
    }
    assert counter_total("aksara.http.request.count", attrs) - before_count == 1
    duration_count, _ = histogram_totals(
        "aksara.http.request.duration",
        {"http.method": "GET", "http.route": "/health"},
    )
    assert duration_count - before_duration_count == 1


async def _resolve_test_user(_: str) -> UserContext:
    return default_user()


def test_malformed_json_logs_and_counts_validation_error() -> None:
    app = create_app(_settings(), user_context_resolver=_resolve_test_user)
    before_errors = counter_total(
        "aksara.errors", {"stage": "api", "error_code": "invalid_request"}
    )
    with TestClient(app) as client, capture_logs() as records:
        response = client.post(
            "/api/v1/questions",
            content="{bad json",
            headers={
                "content-type": "application/json",
                "X-Request-ID": "bad-json-1",
                "Authorization": "Bearer test-token",
            },
        )

    assert response.status_code == 400
    entries = json_logs(records)
    failed = [item for item in entries if item["message"] == "request_validation_failed"]
    assert len(failed) == 1
    assert failed[0]["event"] == "request_validation_failed"
    assert failed[0]["outcome"] == "error"
    assert failed[0]["error_code"] == "invalid_request"
    assert failed[0]["status_code"] == 400
    assert failed[0]["request_id"] == "bad-json-1"
    assert (
        counter_total("aksara.errors", {"stage": "api", "error_code": "invalid_request"})
        - before_errors
        >= 1
    )


def test_api_errors_are_logged_and_counted_without_path_cardinality() -> None:
    app = create_app(_settings())
    before_errors = counter_total("aksara.errors", {"stage": "api", "error_code": "not_found"})
    before_client_errors = counter_total(
        "aksara.http.request.count",
        {
            "http.method": "GET",
            "http.route": "unmatched",
            "http.status_code": 404,
            "outcome": "client_error",
        },
    )
    with TestClient(app) as client, capture_logs() as records:
        response = client.get("/missing-route/CANARY-PATH-SECRET")

    assert response.status_code == 404
    entries = json_logs(records)
    failed = [item for item in entries if item["message"] == "http.request_failed"]
    assert failed
    assert failed[0]["event"] == "http.request_failed"
    assert failed[0]["outcome"] == "error"
    assert failed[0]["error_code"] == "not_found"
    completed = [item for item in entries if item["message"] == "api.request.completed"]
    assert completed
    assert completed[-1]["http_route"] == "unmatched"
    assert completed[-1]["outcome"] == "client_error"
    assert "CANARY-PATH-SECRET" not in formatted_logs(records)
    assert (
        counter_total("aksara.errors", {"stage": "api", "error_code": "not_found"}) - before_errors
        >= 1
    )
    assert (
        counter_total(
            "aksara.http.request.count",
            {
                "http.method": "GET",
                "http.route": "unmatched",
                "http.status_code": 404,
                "outcome": "client_error",
            },
        )
        - before_client_errors
        == 1
    )


def test_query_logs_metrics_tokens_and_estimated_cost(
    sample_results: tuple[SearchResult, ...],
) -> None:
    repository = setup_repository(sample_results)
    service = build_service(
        search_provider=MockSearchProvider(sample_results),
        repository=repository,
        llm_provider=MockLLMProvider(model_id="fake-cost-model"),
        config=RagConfig(
            llm_retry_base_seconds=0.0,
            llm_input_cost_per_million_usd=2.0,
            llm_output_cost_per_million_usd=8.0,
        ),
    )
    before_retrieval_count, _ = histogram_totals("aksara.retrieval.duration", {"outcome": "ok"})
    before_results_count, before_results_sum = histogram_totals(
        "aksara.retrieval.results", {"outcome": "ok"}
    )
    before_llm_count, _ = histogram_totals(
        "aksara.llm.duration", {"model_id": "fake-cost-model", "outcome": "success"}
    )
    token_attrs = {"model_id": "fake-cost-model", "kind": "input"}
    before_input_tokens = counter_total("aksara.llm.tokens", token_attrs)
    before_output_tokens = counter_total(
        "aksara.llm.tokens", {"model_id": "fake-cost-model", "kind": "output"}
    )
    before_cost = counter_total("aksara.llm.estimated_cost", {"model_id": "fake-cost-model"})
    before_outcomes = counter_total(
        "aksara.query.outcomes", {"disposition": "answered", "reason_code": "none"}
    )
    canary_question = "CANARY-QUESTION What should be inspected?"

    with capture_logs() as records:
        outcome = answer_question(
            service,
            canary_question,
            request_id="obs-query-1",
        )

    usage = outcome.usage
    expected_cost = round(
        usage.input_tokens * 2.0 / 1_000_000 + usage.output_tokens * 8.0 / 1_000_000,
        8,
    )
    assert usage.estimated_cost_usd == expected_cost
    formatted = formatted_logs(records)
    assert canary_question not in formatted
    assert sample_results[0].chunk.text not in formatted
    assert sample_results[0].document_metadata.title not in formatted
    entries = json_logs(records)
    retrieval = [item for item in entries if item["message"] == "retrieval.completed"]
    assert retrieval
    assert retrieval[-1]["request_id"] == "obs-query-1"
    assert retrieval[-1]["result_count"] > 0
    assert retrieval[-1]["outcome"] == "ok"
    assert retrieval[-1]["duration_ms"] >= 0
    generation = [item for item in entries if item["message"] == "llm.completed"]
    assert generation
    generation_entry = generation[-1]
    assert generation_entry["model_id"] == "fake-cost-model"
    assert generation_entry["input_tokens"] == usage.input_tokens
    assert generation_entry["output_tokens"] == usage.output_tokens
    assert generation_entry["finish_reason"] == "stop"
    assert generation_entry["estimated_cost_usd"] == expected_cost
    assert generation_entry["duration_ms"] >= 0
    completed = [item for item in entries if item["message"] == "query.completed"]
    assert completed[-1]["request_id"] == "obs-query-1"
    assert completed[-1]["outcome"] == "answered"
    assert completed[-1]["estimated_cost_usd"] == expected_cost

    retrieval_count, _ = histogram_totals("aksara.retrieval.duration", {"outcome": "ok"})
    assert retrieval_count - before_retrieval_count == 1
    result_count, result_sum = histogram_totals("aksara.retrieval.results", {"outcome": "ok"})
    assert result_count - before_results_count == 1
    assert result_sum - before_results_sum == retrieval[-1]["result_count"]
    llm_count, _ = histogram_totals(
        "aksara.llm.duration", {"model_id": "fake-cost-model", "outcome": "success"}
    )
    assert llm_count - before_llm_count == 1
    assert (
        counter_total("aksara.llm.tokens", token_attrs) - before_input_tokens == usage.input_tokens
    )
    assert (
        counter_total("aksara.llm.tokens", {"model_id": "fake-cost-model", "kind": "output"})
        - before_output_tokens
        == usage.output_tokens
    )
    assert counter_total(
        "aksara.llm.estimated_cost", {"model_id": "fake-cost-model"}
    ) - before_cost == pytest.approx(expected_cost)
    assert (
        counter_total("aksara.query.outcomes", {"disposition": "answered", "reason_code": "none"})
        - before_outcomes
        == 1
    )
    data = metric_data()
    assert data is not None
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                for point in metric.data.data_points:
                    serialized = repr(dict(point.attributes or {}))
                    assert canary_question not in serialized
                    assert sample_results[0].chunk.text not in serialized


def test_no_evidence_abstention_records_outcome_without_cost(
    sample_results: tuple[SearchResult, ...],
) -> None:
    service = build_service(
        search_provider=MockSearchProvider(),
        repository=setup_repository(sample_results),
        llm_provider=MockLLMProvider(model_id="fake-cost-model"),
        config=RagConfig(
            llm_retry_base_seconds=0.0,
            llm_input_cost_per_million_usd=2.0,
            llm_output_cost_per_million_usd=8.0,
        ),
    )
    before_outcomes = counter_total(
        "aksara.query.outcomes",
        {"disposition": "abstained", "reason_code": "no_evidence"},
    )
    before_cost = counter_total("aksara.llm.estimated_cost", {"model_id": "fake-cost-model"})

    outcome = answer_question(service, "anything", request_id="obs-empty-1")

    assert outcome.usage.estimated_cost_usd == 0.0
    assert outcome.usage.input_tokens == 0
    assert outcome.usage.output_tokens == 0
    assert (
        counter_total(
            "aksara.query.outcomes",
            {"disposition": "abstained", "reason_code": "no_evidence"},
        )
        - before_outcomes
        == 1
    )
    assert (
        counter_total("aksara.llm.estimated_cost", {"model_id": "fake-cost-model"}) == before_cost
    )


def test_llm_failure_logs_and_counts_retries_without_error_content(
    sample_results: tuple[SearchResult, ...],
) -> None:
    canary = "CANARY-PROVIDER-ERROR-DETAIL"
    service = build_service(
        search_provider=MockSearchProvider(sample_results),
        repository=setup_repository(sample_results),
        llm_provider=MockLLMProvider(
            model_id="fake-failing-model",
            fail_with=LLMProviderError(canary),
        ),
        config=RagConfig(llm_max_retries=1, llm_retry_base_seconds=0.0),
    )
    before_retries = counter_total(
        "aksara.retries", {"stage": "llm", "error_code": "llm_provider_unavailable"}
    )
    before_errors = counter_total(
        "aksara.errors", {"stage": "llm", "error_code": "llm_provider_unavailable"}
    )
    before_duration_count, _ = histogram_totals("aksara.llm.duration", {"outcome": "error"})

    with capture_logs() as records, pytest.raises(LLMProviderError):
        answer_question(service, "What should be inspected?", request_id="obs-fail-1")

    formatted = formatted_logs(records)
    assert canary not in formatted
    entries = json_logs(records)
    assert len([item for item in entries if item["message"] == "llm.provider_error"]) == 2
    retry = [item for item in entries if item["message"] == "llm.retry_scheduled"]
    assert len(retry) == 1
    assert retry[0]["error_code"] == "llm_provider_unavailable"
    failed = [item for item in entries if item["message"] == "llm.failed"]
    assert len(failed) == 1
    assert failed[0]["error_code"] == "llm_provider_unavailable"
    assert failed[0]["outcome"] == "error"
    assert (
        counter_total(
            "aksara.retries",
            {"stage": "llm", "error_code": "llm_provider_unavailable"},
        )
        - before_retries
        == 1
    )
    assert (
        counter_total(
            "aksara.errors",
            {"stage": "llm", "error_code": "llm_provider_unavailable"},
        )
        - before_errors
        == 1
    )
    duration_count, _ = histogram_totals("aksara.llm.duration", {"outcome": "error"})
    assert duration_count - before_duration_count == 1
