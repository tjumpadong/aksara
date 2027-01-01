"""Latency statistics, scenario metrics, and report comparison helpers."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


def percentile(values: Sequence[float], percent: float) -> float:
    """Return a percentile using linear interpolation between order statistics."""

    if not values:
        raise ValueError("percentile requires at least one value")
    if not 0.0 <= percent <= 100.0:
        raise ValueError("percent must be between 0 and 100")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * (percent / 100.0)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


@dataclass(frozen=True, slots=True)
class LatencyDistribution:
    """Aggregate latency statistics in milliseconds."""

    count: int
    min_ms: float
    max_ms: float
    avg_ms: float
    p50_ms: float
    p95_ms: float
    p99_ms: float

    @classmethod
    def from_latencies(cls, latencies_ms: Sequence[float]) -> LatencyDistribution:
        if not latencies_ms:
            return cls(
                count=0,
                min_ms=0.0,
                max_ms=0.0,
                avg_ms=0.0,
                p50_ms=0.0,
                p95_ms=0.0,
                p99_ms=0.0,
            )
        return cls(
            count=len(latencies_ms),
            min_ms=round(min(latencies_ms), 3),
            max_ms=round(max(latencies_ms), 3),
            avg_ms=round(sum(latencies_ms) / len(latencies_ms), 3),
            p50_ms=round(percentile(latencies_ms, 50), 3),
            p95_ms=round(percentile(latencies_ms, 95), 3),
            p99_ms=round(percentile(latencies_ms, 99), 3),
        )

    def to_dict(self) -> dict[str, float | int]:
        return {
            "count": self.count,
            "min_ms": self.min_ms,
            "max_ms": self.max_ms,
            "avg_ms": self.avg_ms,
            "p50_ms": self.p50_ms,
            "p95_ms": self.p95_ms,
            "p99_ms": self.p99_ms,
        }


def scenario_metrics(
    latencies_ms: Sequence[float],
    *,
    error_count: int,
    elapsed_seconds: float,
) -> dict[str, float | int]:
    """Build standard latency, error-rate, and throughput metrics for a scenario."""

    distribution = LatencyDistribution.from_latencies(latencies_ms)
    success_count = len(latencies_ms)
    total_count = success_count + error_count
    throughput = success_count / elapsed_seconds if elapsed_seconds > 0 else 0.0
    error_rate = error_count / total_count if total_count > 0 else 0.0
    return {
        **distribution.to_dict(),
        "success_count": success_count,
        "error_count": error_count,
        "error_rate": round(error_rate, 6),
        "elapsed_seconds": round(elapsed_seconds, 6),
        "throughput_per_second": round(throughput, 3),
    }


def _standard_metrics(scenario: dict[str, Any]) -> dict[str, float | int]:
    metrics = scenario.get("metrics", {})
    if not isinstance(metrics, dict):
        return {}
    keys = (
        "count",
        "success_count",
        "error_count",
        "error_rate",
        "elapsed_seconds",
        "throughput_per_second",
        "avg_ms",
        "p50_ms",
        "p95_ms",
        "p99_ms",
        "min_ms",
        "max_ms",
    )
    return {key: metrics[key] for key in keys if isinstance(metrics.get(key), int | float)}


def _percent_change(before: float | int, after: float | int) -> float | None:
    if before == 0:
        return None
    return round(((after - before) / before) * 100.0, 2)


def compare_reports(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare standard scenario metrics between two benchmark reports."""

    before_scenarios = before.get("scenarios", {})
    after_scenarios = after.get("scenarios", {})
    if not isinstance(before_scenarios, dict) or not isinstance(after_scenarios, dict):
        raise ValueError("reports must contain a scenarios object")

    scenario_names = sorted(set(before_scenarios) | set(after_scenarios))
    comparisons: dict[str, dict[str, Any]] = {}
    for name in scenario_names:
        before_scenario = before_scenarios.get(name)
        after_scenario = after_scenarios.get(name)
        before_metrics = (
            _standard_metrics(before_scenario) if isinstance(before_scenario, dict) else {}
        )
        after_metrics = (
            _standard_metrics(after_scenario) if isinstance(after_scenario, dict) else {}
        )
        delta: dict[str, float | None] = {}
        for key in ("avg_ms", "p50_ms", "p95_ms", "p99_ms", "throughput_per_second"):
            if key in before_metrics and key in after_metrics:
                delta[f"{key}_pct"] = _percent_change(before_metrics[key], after_metrics[key])
        comparisons[name] = {
            "before": before_metrics,
            "after": after_metrics,
            "delta": delta,
        }

    return {
        "report_version": "1.0",
        "before": {
            "label": before.get("label"),
            "generated_at": before.get("generated_at"),
            "git_commit": before.get("environment", {}).get("git_commit"),
        },
        "after": {
            "label": after.get("label"),
            "generated_at": after.get("generated_at"),
            "git_commit": after.get("environment", {}).get("git_commit"),
        },
        "scenarios": comparisons,
    }


def _format_value(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def render_comparison_markdown(comparison: dict[str, Any]) -> str:
    """Render a compact Markdown table from a comparison payload."""

    lines = [
        "| Scenario | Metric | Before | After | Change |",
        "|---|---|---:|---:|---:|",
    ]
    scenarios = comparison.get("scenarios", {})
    if not isinstance(scenarios, dict):
        return "\n".join(lines) + "\n"
    for name, payload in scenarios.items():
        if not isinstance(payload, dict):
            continue
        before = payload.get("before", {})
        after = payload.get("after", {})
        delta = payload.get("delta", {})
        if (
            not isinstance(before, dict)
            or not isinstance(after, dict)
            or not isinstance(delta, dict)
        ):
            continue
        for metric in ("p50_ms", "p95_ms", "avg_ms", "throughput_per_second", "error_rate"):
            if metric not in before and metric not in after:
                continue
            change_key = f"{metric}_pct"
            change = delta.get(change_key)
            change_text = "-" if change is None else f"{change:+.2f}%"
            lines.append(
                f"| `{name}` | `{metric}` | {_format_value(before.get(metric))} | "
                f"{_format_value(after.get(metric))} | {change_text} |"
            )
    return "\n".join(lines) + "\n"
