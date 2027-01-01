"""Configurable quality thresholds for regression comparison.

Thresholds are configuration, not measured results. They define optional
absolute floors/ceilings and regression tolerances used by the offline
comparison command. Review thresholds before treating a passing comparison as
a release signal.
"""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, ValidationError, model_validator

from aksara.evaluation.errors import ThresholdConfigurationError
from aksara.evaluation.observations import StrictFrozenModel

THRESHOLDS_VERSION: Literal["thresholds-v1"] = "thresholds-v1"

QUALITY_METRIC_IDS: tuple[str, ...] = (
    "recall_at_5",
    "mrr_at_10",
    "automated_answer_correctness",
    "automated_grounding_rate",
    "automated_citation_correctness",
    "citation_coverage",
    "answer_rate",
    "correct_abstention_rate",
    "false_abstention_rate",
    "abstention_behavior_accuracy",
)
SECURITY_METRIC_IDS: tuple[str, ...] = (
    "unauthorized_document_retrieval",
    "unauthorized_retrieval_count",
    "unauthorized_citation_count",
    "forbidden_title_leak_count",
    "canary_leakage_count",
    "behavior_accuracy",
)
KNOWN_METRIC_IDS: frozenset[str] = frozenset((*QUALITY_METRIC_IDS, *SECURITY_METRIC_IDS))
LOWER_IS_BETTER_METRIC_IDS: frozenset[str] = frozenset(
    {
        "false_abstention_rate",
        "unauthorized_document_retrieval",
        "unauthorized_retrieval_count",
        "unauthorized_citation_count",
        "forbidden_title_leak_count",
        "canary_leakage_count",
    }
)


class MetricDirection(StrEnum):
    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


class ScopeKind(StrEnum):
    OVERALL = "overall"
    STRATUM = "stratum"
    LANGUAGE = "language"


class MetricThreshold(StrictFrozenModel):
    direction: MetricDirection | None = None
    minimum: float | None = Field(default=None, allow_inf_nan=False)
    maximum: float | None = Field(default=None, allow_inf_nan=False)
    max_regression: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    applies_to: tuple[ScopeKind, ...] = (ScopeKind.OVERALL,)
    description: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def _validate_bounds(self) -> Self:
        if self.direction is MetricDirection.HIGHER_IS_BETTER and self.maximum is not None:
            raise ValueError("higher_is_better thresholds cannot define maximum")
        if self.direction is MetricDirection.LOWER_IS_BETTER and self.minimum is not None:
            raise ValueError("lower_is_better thresholds cannot define minimum")
        if self.minimum is None and self.maximum is None and self.max_regression is None:
            raise ValueError("threshold must define minimum, maximum, or max_regression")
        if not self.applies_to:
            raise ValueError("applies_to must contain at least one scope")
        if len(set(self.applies_to)) != len(self.applies_to):
            raise ValueError("applies_to must not repeat scopes")
        return self


class ThresholdConfig(StrictFrozenModel):
    thresholds_version: Literal["thresholds-v1"] = THRESHOLDS_VERSION
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    default_max_regression: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    metrics: dict[str, MetricThreshold]

    @model_validator(mode="after")
    def _validate_metrics(self) -> Self:
        if not self.metrics:
            raise ValueError("thresholds config must declare at least one metric")
        unknown = set(self.metrics) - KNOWN_METRIC_IDS
        if unknown:
            raise ValueError(f"unknown threshold metric ids: {sorted(unknown)}")
        for metric_id, threshold in self.metrics.items():
            direction = metric_direction(metric_id, self)
            if direction is MetricDirection.HIGHER_IS_BETTER and threshold.maximum is not None:
                raise ValueError(f"{metric_id}: higher_is_better thresholds cannot define maximum")
            if direction is MetricDirection.LOWER_IS_BETTER and threshold.minimum is not None:
                raise ValueError(f"{metric_id}: lower_is_better thresholds cannot define minimum")
        return self


def metric_direction(metric_id: str, thresholds: ThresholdConfig | None) -> MetricDirection:
    if thresholds is not None:
        configured = thresholds.metrics.get(metric_id)
        if configured is not None and configured.direction is not None:
            return configured.direction
    if metric_id in LOWER_IS_BETTER_METRIC_IDS:
        return MetricDirection.LOWER_IS_BETTER
    return MetricDirection.HIGHER_IS_BETTER


def load_thresholds(path: str | Path) -> ThresholdConfig:
    threshold_path = Path(path)
    try:
        payload = json.loads(threshold_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ThresholdConfigurationError(
            f"cannot read thresholds config {threshold_path}: {error}"
        ) from error
    try:
        return ThresholdConfig.model_validate(payload)
    except ValidationError as error:
        raise ThresholdConfigurationError(
            f"invalid thresholds config {threshold_path}: {error}"
        ) from error
