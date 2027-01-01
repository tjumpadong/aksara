from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aksara.evaluation.comparison import (
    COMPARISON_VERSION,
    compare_evaluations,
    load_evaluation_report,
)
from aksara.evaluation.dataset import load_dataset
from aksara.evaluation.errors import ReportValidationError
from aksara.evaluation.metrics import MetricValue
from aksara.evaluation.observations import Observation, SubjectRequest
from aksara.evaluation.runner import EvaluationReport, Subject, run_evaluation
from aksara.evaluation.thresholds import (
    MetricThreshold,
    ScopeKind,
    ThresholdConfig,
    load_thresholds,
)
from tests.evaluation.production_support import (
    PRODUCTION_REPORT_PATH,
    PRODUCTION_REPORTED_AT,
    PRODUCTION_SMOKE_CONFIG,
    build_production_subject,
    run_production_smoke,
)
from tests.evaluation.support import DEFAULT_THRESHOLDS_PATH, GOLDEN_DATASET_PATH

FIXED_COMPARISON_AT = datetime(2026, 12, 16, 13, 0, tzinfo=UTC)


class _DegradedRetrievalSubject:
    def __init__(self, inner: Subject, query_id: str) -> None:
        self._inner = inner
        self._query_id = query_id

    async def submit(self, request: SubjectRequest) -> Observation:
        observation = await self._inner.submit(request)
        if request.query_id != self._query_id:
            return observation
        return observation.model_copy(update={"retrieved": ()})


def test_identical_reports_pass_regression_comparison_without_thresholds() -> None:
    report = asyncio.run(run_production_smoke())
    comparison = compare_evaluations(
        report,
        report,
        generated_at=FIXED_COMPARISON_AT,
    )

    assert comparison.comparison_version == COMPARISON_VERSION
    assert comparison.compatible is True
    assert comparison.incompatibilities == ()
    assert comparison.thresholds_version is None
    assert comparison.regressions == ()
    assert comparison.threshold_failures == ()
    assert comparison.query_regressions == ()
    assert comparison.gate.decision == "pass"
    assert comparison.gate.advisory is True
    assert comparison.gate.thresholds_configured is False
    assert comparison.overall["recall_at_5"].delta == 0.0
    assert comparison.overall["recall_at_5"].status == "pass"
    assert comparison.overall["recall_at_5"].threshold_status == "not_configured"
    assert comparison.security["unauthorized_document_retrieval"].current_value == 0.0
    assert comparison.security["canary_leakage_count"].current_value == 0.0
    assert comparison.by_stratum
    assert comparison.by_language
    assert comparison.human_review_not_evaluated == (
        "human_reviewed_answer_accuracy",
        "human_grounding_rate",
        "human_citation_support_accuracy",
    )


def test_default_thresholds_report_quality_target_failures_honestly() -> None:
    report = asyncio.run(run_production_smoke())
    thresholds = load_thresholds(DEFAULT_THRESHOLDS_PATH)
    comparison = compare_evaluations(
        report,
        report,
        thresholds=thresholds,
        generated_at=FIXED_COMPARISON_AT,
    )

    assert comparison.compatible is True
    assert comparison.thresholds_version == "thresholds-v1"
    assert comparison.regressions == ()
    assert comparison.gate.decision == "fail"
    assert comparison.gate.thresholds_configured is True
    failed_metrics = {failure.metric_id for failure in comparison.threshold_failures}
    assert failed_metrics == {"recall_at_5", "mrr_at_10"}
    assert comparison.overall["recall_at_5"].threshold_status == "fail"
    assert comparison.overall["mrr_at_10"].threshold_status == "fail"
    assert comparison.overall["correct_abstention_rate"].threshold_status == "pass"
    assert comparison.overall["citation_coverage"].threshold_status == "pass"
    assert comparison.security["canary_leakage_count"].threshold_status == "pass"
    assert comparison.by_stratum["thai"]["recall_at_5"].threshold_status == "not_configured"
    assert any("threshold failure" in reason for reason in comparison.gate.reasons)


def test_threshold_pass_path_and_scope_selection() -> None:
    report = asyncio.run(run_production_smoke())
    thresholds = ThresholdConfig(
        metrics={
            "recall_at_5": MetricThreshold(
                minimum=0.5,
                applies_to=(ScopeKind.OVERALL,),
            ),
            "mrr_at_10": MetricThreshold(
                minimum=0.99,
                applies_to=(ScopeKind.STRATUM,),
            ),
        }
    )
    comparison = compare_evaluations(
        report,
        report,
        thresholds=thresholds,
        generated_at=FIXED_COMPARISON_AT,
    )

    assert comparison.overall["recall_at_5"].threshold_status == "pass"
    assert comparison.overall["mrr_at_10"].threshold_status == "not_configured"
    assert comparison.by_stratum["thai"]["mrr_at_10"].threshold_status == "fail"
    assert comparison.by_stratum["thai"]["recall_at_5"].threshold_status == "not_configured"
    assert comparison.gate.decision == "fail"
    assert {failure.metric_id for failure in comparison.threshold_failures} == {"mrr_at_10"}
    assert all(failure.scope is ScopeKind.STRATUM for failure in comparison.threshold_failures)


def test_retrieval_degradation_is_reported_as_metric_and_query_regressions() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)
    baseline = asyncio.run(run_production_smoke())
    inner = asyncio.run(build_production_subject(dataset))
    degraded_subject = _DegradedRetrievalSubject(inner, "q-001")

    async def build_current() -> EvaluationReport:
        return await run_evaluation(
            dataset,
            degraded_subject,
            config=PRODUCTION_SMOKE_CONFIG,
            recorded_at=PRODUCTION_REPORTED_AT.replace(minute=45),
        )

    current = asyncio.run(build_current())
    comparison = compare_evaluations(
        baseline,
        current,
        generated_at=FIXED_COMPARISON_AT,
    )

    assert comparison.compatible is True
    assert comparison.gate.decision == "fail"
    overall_recall = comparison.overall["recall_at_5"]
    assert overall_recall.regression is True
    assert overall_recall.regression_amount is not None
    assert overall_recall.regression_amount > 0.0
    assert overall_recall.delta is not None and overall_recall.delta < 0.0
    regression_keys = {
        (finding.scope, finding.scope_key, finding.metric_id) for finding in comparison.regressions
    }
    assert (ScopeKind.OVERALL, "overall", "recall_at_5") in regression_keys
    assert (ScopeKind.OVERALL, "overall", "mrr_at_10") in regression_keys
    assert any(
        finding.kind == "value_regression"
        and finding.metric_id == "recall_at_5"
        and "exceeds tolerance" in finding.detail
        for finding in comparison.regressions
    )
    query_findings = {(item.query_id, item.metric_id) for item in comparison.query_regressions}
    assert ("q-001", "recall_at_5") in query_findings
    assert ("q-001", "mrr_at_10") in query_findings
    assert any("regression" in reason for reason in comparison.gate.reasons)


def test_missing_metric_in_current_report_is_flagged_as_unavailable_regression() -> None:
    baseline = asyncio.run(run_production_smoke())
    metrics = baseline.summary.quality.metrics.model_copy(
        update={"recall_at_5": MetricValue(value=None, n=0, ci_95=None)}
    )
    quality_summary = baseline.summary.quality.model_copy(update={"metrics": metrics})
    summary = baseline.summary.model_copy(update={"quality": quality_summary})
    current = baseline.model_copy(update={"summary": summary})

    comparison = compare_evaluations(baseline, current, generated_at=FIXED_COMPARISON_AT)

    delta = comparison.overall["recall_at_5"]
    assert delta.current_value is None
    assert delta.status == "fail"
    assert any(
        finding.metric_id == "recall_at_5" and finding.kind == "metric_unavailable"
        for finding in comparison.regressions
    )
    assert comparison.gate.decision == "fail"


def test_incompatible_reports_are_rejected_without_comparison() -> None:
    baseline = asyncio.run(run_production_smoke())
    changed_run = baseline.manifest.run.model_copy(
        update={"configuration_hash": "different-configuration"}
    )
    changed_manifest = baseline.manifest.model_copy(update={"run": changed_run})
    current = baseline.model_copy(update={"manifest": changed_manifest})

    comparison = compare_evaluations(baseline, current, generated_at=FIXED_COMPARISON_AT)

    assert comparison.compatible is False
    assert comparison.gate.decision == "invalid"
    assert comparison.overall == {}
    assert comparison.security == {}
    assert comparison.by_stratum == {}
    assert comparison.by_language == {}
    assert comparison.regressions == ()
    assert any("run.configuration_hash" in issue for issue in comparison.incompatibilities)
    assert any("not comparable" in reason for reason in comparison.gate.reasons)


def test_incomplete_current_run_invalidates_comparison() -> None:
    baseline = asyncio.run(run_production_smoke())
    current = baseline.model_copy(update={"status": "incomplete"})

    comparison = compare_evaluations(baseline, current, generated_at=FIXED_COMPARISON_AT)

    assert comparison.compatible is True
    assert comparison.gate.decision == "invalid"
    assert any("current run status is incomplete" in reason for reason in comparison.gate.reasons)


def test_load_evaluation_report_reads_committed_report_and_rejects_invalid_payload(
    tmp_path: Path,
) -> None:
    report = load_evaluation_report(PRODUCTION_REPORT_PATH)
    assert report.manifest.dataset.dataset_id == "aksara-golden"
    assert report.status == "complete"

    with pytest.raises(ReportValidationError, match="cannot read"):
        load_evaluation_report(tmp_path / "missing.json")
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    with pytest.raises(ReportValidationError, match="cannot read"):
        load_evaluation_report(invalid)
    malformed = tmp_path / "malformed.json"
    malformed.write_text('{"status": "complete"}', encoding="utf-8")
    with pytest.raises(ReportValidationError, match="invalid evaluation report"):
        load_evaluation_report(malformed)
