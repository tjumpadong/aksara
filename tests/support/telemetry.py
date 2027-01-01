"""Test helpers for in-memory OpenTelemetry collection and log capture."""

import json
import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from aksara.observability.logging import JsonLogFormatter
from aksara.observability.tracing import SanitizingSpanExporter

_SPAN_EXPORTER = InMemorySpanExporter()
_METRIC_READER = InMemoryMetricReader()
_PROVIDERS_READY = False


def ensure_telemetry_providers() -> None:
    global _PROVIDERS_READY
    if _PROVIDERS_READY:
        return
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(SanitizingSpanExporter(_SPAN_EXPORTER)))
    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(MeterProvider(metric_readers=[_METRIC_READER]))
    _PROVIDERS_READY = True


def span_exporter() -> InMemorySpanExporter:
    ensure_telemetry_providers()
    return _SPAN_EXPORTER


def reset_spans() -> None:
    ensure_telemetry_providers()
    _SPAN_EXPORTER.clear()


def finished_spans() -> tuple[Any, ...]:
    ensure_telemetry_providers()
    return tuple(_SPAN_EXPORTER.get_finished_spans())


def metric_data() -> Any | None:
    ensure_telemetry_providers()
    return _METRIC_READER.get_metrics_data()


def _matches(attributes: Mapping[str, object], required: Mapping[str, object] | None) -> bool:
    if required is None:
        return True
    return all(attributes.get(key) == value for key, value in required.items())


def counter_total(name: str, required: Mapping[str, object] | None = None) -> float:
    data = metric_data()
    if data is None:
        return 0.0
    total = 0.0
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                if metric.name != name:
                    continue
                for point in metric.data.data_points:
                    if not _matches(point.attributes or {}, required):
                        continue
                    value = getattr(point, "value", None)
                    if isinstance(value, int | float):
                        total += float(value)
    return total


def histogram_totals(
    name: str,
    required: Mapping[str, object] | None = None,
) -> tuple[int, float]:
    data = metric_data()
    if data is None:
        return 0, 0.0
    count = 0
    total = 0.0
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                if metric.name != name:
                    continue
                for point in metric.data.data_points:
                    if not _matches(point.attributes or {}, required):
                        continue
                    point_count = getattr(point, "count", None)
                    point_sum = getattr(point, "sum", None)
                    if isinstance(point_count, int | float) and isinstance(point_sum, int | float):
                        count += int(point_count)
                        total += float(point_sum)
    return count, total


def counter_attributes(name: str) -> set[tuple[tuple[str, object], ...]]:
    data = metric_data()
    if data is None:
        return set()
    result: set[tuple[tuple[str, object], ...]] = set()
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                if metric.name != name:
                    continue
                for point in metric.data.data_points:
                    result.add(tuple(sorted((point.attributes or {}).items())))
    return result


class CapturedLogs:
    """Log entries formatted as JSON at emit time, preserving request/trace context."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.lines: list[str] = []

    def text(self) -> str:
        return "\n".join(self.lines)


class _CaptureHandler(logging.Handler):
    def __init__(self, captured: CapturedLogs) -> None:
        super().__init__()
        self._captured = captured
        self._formatter = JsonLogFormatter()

    def emit(self, record: logging.LogRecord) -> None:
        line = self._formatter.format(record)
        self._captured.lines.append(line)
        self._captured.entries.append(json.loads(line))


@contextmanager
def capture_logs(level: int = logging.INFO) -> Iterator[CapturedLogs]:
    captured = CapturedLogs()
    logger = logging.getLogger("aksara")
    previous_level = logger.level
    handler = _CaptureHandler(captured)
    logger.setLevel(level)
    logger.addHandler(handler)
    try:
        yield captured
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


def json_logs(captured: CapturedLogs) -> list[dict[str, Any]]:
    return captured.entries


def formatted_logs(captured: CapturedLogs) -> str:
    return captured.text()
