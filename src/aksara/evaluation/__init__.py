"""Aksara offline evaluation package."""

from aksara.evaluation.comparison import (
    COMPARISON_VERSION,
    EvaluationComparison,
    compare_evaluations,
    load_evaluation_report,
)
from aksara.evaluation.dataset import GoldenDataset, load_dataset
from aksara.evaluation.inspection import (
    INSPECTION_VERSION,
    RetrievalInspection,
    inspect_retrieval,
)
from aksara.evaluation.metrics import METRICS_VERSION, MetricValue
from aksara.evaluation.observations import CaptureRecord, Observation, SubjectRequest
from aksara.evaluation.runner import (
    REPORT_VERSION,
    EvaluationReport,
    HttpApiSubject,
    ReplaySubject,
    RunConfiguration,
    run_evaluation,
)
from aksara.evaluation.thresholds import (
    THRESHOLDS_VERSION,
    ThresholdConfig,
    load_thresholds,
)

__all__ = [
    "COMPARISON_VERSION",
    "INSPECTION_VERSION",
    "METRICS_VERSION",
    "REPORT_VERSION",
    "THRESHOLDS_VERSION",
    "CaptureRecord",
    "EvaluationComparison",
    "EvaluationReport",
    "GoldenDataset",
    "HttpApiSubject",
    "MetricValue",
    "Observation",
    "ReplaySubject",
    "RetrievalInspection",
    "RunConfiguration",
    "SubjectRequest",
    "ThresholdConfig",
    "compare_evaluations",
    "inspect_retrieval",
    "load_dataset",
    "load_evaluation_report",
    "load_thresholds",
    "run_evaluation",
]
