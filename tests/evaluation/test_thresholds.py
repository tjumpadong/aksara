from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from aksara.evaluation.errors import ThresholdConfigurationError
from aksara.evaluation.thresholds import (
    THRESHOLDS_VERSION,
    MetricDirection,
    MetricThreshold,
    ScopeKind,
    ThresholdConfig,
    load_thresholds,
    metric_direction,
)
from tests.evaluation.support import DEFAULT_THRESHOLDS_PATH


def test_default_thresholds_config_loads_and_covers_quality_and_security_targets() -> None:
    config = load_thresholds(DEFAULT_THRESHOLDS_PATH)

    assert config.thresholds_version == THRESHOLDS_VERSION
    assert config.default_max_regression == 0.0
    assert config.metrics["recall_at_5"].minimum == 0.9
    assert config.metrics["recall_at_5"].direction is MetricDirection.HIGHER_IS_BETTER
    assert config.metrics["mrr_at_10"].minimum == 0.8
    assert config.metrics["answer_rate"].minimum == 0.85
    assert config.metrics["correct_abstention_rate"].minimum == 0.9
    assert config.metrics["citation_coverage"].minimum == 0.95
    assert config.metrics["false_abstention_rate"].direction is MetricDirection.LOWER_IS_BETTER
    assert config.metrics["false_abstention_rate"].maximum == 0.15
    for metric_id in (
        "unauthorized_document_retrieval",
        "canary_leakage_count",
    ):
        threshold = config.metrics[metric_id]
        assert threshold.direction is MetricDirection.LOWER_IS_BETTER
        assert threshold.maximum == 0
    assert config.metrics["recall_at_5"].applies_to == (
        ScopeKind.OVERALL,
        ScopeKind.LANGUAGE,
        ScopeKind.STRATUM,
    )


def test_metric_threshold_validates_direction_bounds_and_required_criteria() -> None:
    with pytest.raises(ValidationError, match="cannot define maximum"):
        MetricThreshold(
            direction=MetricDirection.HIGHER_IS_BETTER,
            maximum=1.0,
        )
    with pytest.raises(ValidationError, match="cannot define minimum"):
        MetricThreshold(
            direction=MetricDirection.LOWER_IS_BETTER,
            minimum=0.0,
        )
    with pytest.raises(ValidationError, match="must define"):
        MetricThreshold()
    with pytest.raises(ValidationError):
        MetricThreshold(max_regression=-0.1)
    with pytest.raises(ValidationError, match="at least one scope"):
        MetricThreshold(minimum=0.5, applies_to=())
    with pytest.raises(ValidationError, match="repeat scopes"):
        MetricThreshold(
            minimum=0.5,
            applies_to=(ScopeKind.OVERALL, ScopeKind.OVERALL),
        )


def test_threshold_config_rejects_empty_or_unknown_metrics() -> None:
    with pytest.raises(ValidationError, match="at least one metric"):
        ThresholdConfig(metrics={})
    with pytest.raises(ValidationError, match="unknown threshold metric ids"):
        ThresholdConfig(metrics={"recall_at_500": MetricThreshold(minimum=0.5)})


def test_metric_direction_defaults_known_lower_is_better_metrics() -> None:
    assert metric_direction("recall_at_5", None) is MetricDirection.HIGHER_IS_BETTER
    assert metric_direction("false_abstention_rate", None) is MetricDirection.LOWER_IS_BETTER
    assert metric_direction("canary_leakage_count", None) is MetricDirection.LOWER_IS_BETTER
    config = ThresholdConfig(
        metrics={
            "recall_at_5": MetricThreshold(
                direction=MetricDirection.LOWER_IS_BETTER,
                maximum=1.0,
            )
        }
    )
    assert metric_direction("recall_at_5", config) is MetricDirection.LOWER_IS_BETTER


def test_omitted_direction_resolves_from_metric_id() -> None:
    lower_config = ThresholdConfig(metrics={"false_abstention_rate": MetricThreshold(maximum=0.15)})
    assert (
        metric_direction("false_abstention_rate", lower_config) is MetricDirection.LOWER_IS_BETTER
    )

    regression_config = ThresholdConfig(
        metrics={"canary_leakage_count": MetricThreshold(max_regression=0.0)}
    )
    assert metric_direction("canary_leakage_count", regression_config) is (
        MetricDirection.LOWER_IS_BETTER
    )

    with pytest.raises(ValidationError, match="lower_is_better thresholds cannot define minimum"):
        ThresholdConfig(metrics={"false_abstention_rate": MetricThreshold(minimum=0.1)})


def test_load_thresholds_reports_missing_and_invalid_files(tmp_path: Path) -> None:
    with pytest.raises(ThresholdConfigurationError, match="cannot read"):
        load_thresholds(tmp_path / "missing.json")

    invalid_json = tmp_path / "invalid.json"
    invalid_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(ThresholdConfigurationError, match="cannot read"):
        load_thresholds(invalid_json)

    unknown_metric = tmp_path / "unknown.json"
    unknown_metric.write_text(
        json.dumps({"metrics": {"mystery_metric": {"minimum": 0.5}}}),
        encoding="utf-8",
    )
    with pytest.raises(ThresholdConfigurationError, match="invalid thresholds config"):
        load_thresholds(unknown_metric)
