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
from aksara.evaluation.runner import (
    EvaluationReport,
    QualityQueryResult,
    SecurityCaseResult,
    Subject,
    run_evaluation,
)
from aksara.evaluation.thresholds import (
    MetricDirection,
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


def _replace_quality_result(
    report: EvaluationReport,
    replacement: QualityQueryResult,
) -> EvaluationReport:
    results = tuple(
        replacement if result.query_id == replacement.query_id else result
        for result in report.results.quality
    )
    return report.model_copy(
        update={"results": report.results.model_copy(update={"quality": results})}
    )


def _replace_security_result(
    report: EvaluationReport,
    replacement: SecurityCaseResult,
) -> EvaluationReport:
    results = tuple(
        replacement if result.query_id == replacement.query_id else result
        for result in report.results.security
    )
    return report.model_copy(
        update={"results": report.results.model_copy(update={"security": results})}
    )


def _with_quality_value(report: EvaluationReport, metric_id: str, value: float) -> EvaluationReport:
    metrics = report.summary.quality.metrics.model_copy(
        update={metric_id: MetricValue(value=value, n=13)}
    )
    quality = report.summary.quality.model_copy(update={"metrics": metrics})
    summary = report.summary.model_copy(update={"quality": quality})
    return report.model_copy(update={"summary": summary})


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
    assert comparison.by_stratum["thai"]["recall_at_5"].threshold_status == "fail"
    assert comparison.by_stratum["ambiguous"]["recall_at_5"].threshold_status == "not_applicable"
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


def test_configured_threshold_missing_at_overall_fails_gate() -> None:
    baseline = asyncio.run(run_production_smoke())
    metrics = baseline.summary.quality.metrics.model_copy(
        update={"citation_coverage": MetricValue(value=None, n=0, ci_95=None)}
    )
    quality = baseline.summary.quality.model_copy(update={"metrics": metrics})
    summary = baseline.summary.model_copy(update={"quality": quality})
    report = baseline.model_copy(update={"summary": summary})
    thresholds = ThresholdConfig(metrics={"citation_coverage": MetricThreshold(minimum=0.95)})

    comparison = compare_evaluations(report, report, thresholds=thresholds)

    assert comparison.gate.decision == "fail"
    assert comparison.overall["citation_coverage"].threshold_status == "not_evaluated"
    assert [gap.metric_id for gap in comparison.unevaluated_thresholds] == ["citation_coverage"]
    assert comparison.threshold_failures == ()
    assert any("unevaluated threshold" in reason for reason in comparison.gate.reasons)
    assert not any(
        "all configured thresholds passed" in reason for reason in comparison.gate.reasons
    )


def test_configured_threshold_missing_at_subscope_is_not_applicable() -> None:
    report = asyncio.run(run_production_smoke())
    thresholds = ThresholdConfig(
        metrics={
            "citation_coverage": MetricThreshold(
                minimum=0.95,
                applies_to=(ScopeKind.STRATUM,),
            )
        }
    )

    comparison = compare_evaluations(report, report, thresholds=thresholds)

    assert comparison.by_stratum["thai"]["citation_coverage"].threshold_status == "pass"
    assert (
        comparison.by_stratum["ambiguous"]["citation_coverage"].threshold_status == "not_applicable"
    )
    assert comparison.unevaluated_thresholds == ()
    assert comparison.gate.decision == "pass"


def test_balanced_query_regression_fails_gate_even_when_overall_unchanged() -> None:
    baseline = asyncio.run(run_production_smoke())
    q1 = next(item for item in baseline.results.quality if item.query_id == "q-001")
    q7 = next(item for item in baseline.results.quality if item.query_id == "q-007")
    degraded_q1 = q1.model_copy(
        update={"metrics": q1.metrics.model_copy(update={"recall_at_5": 0.0, "mrr_at_10": 0.0})}
    )
    improved_q7 = q7.model_copy(
        update={"metrics": q7.metrics.model_copy(update={"recall_at_5": 1.0, "mrr_at_10": 1.0})}
    )
    current = _replace_quality_result(baseline, degraded_q1)
    current = _replace_quality_result(current, improved_q7)

    comparison = compare_evaluations(baseline, current)

    assert comparison.overall["recall_at_5"].delta == 0.0
    assert comparison.regressions == ()
    query_findings = {(item.query_id, item.metric_id) for item in comparison.query_regressions}
    assert ("q-001", "recall_at_5") in query_findings
    assert ("q-001", "mrr_at_10") in query_findings
    assert comparison.gate.decision == "fail"
    assert any("query regression" in reason for reason in comparison.gate.reasons)


def test_omitted_direction_uses_lower_is_better_for_regression() -> None:
    baseline = asyncio.run(run_production_smoke())
    thresholds = ThresholdConfig(
        metrics={"false_abstention_rate": MetricThreshold(max_regression=0.05)}
    )
    worse = _with_quality_value(baseline, "false_abstention_rate", 0.2)
    comparison = compare_evaluations(baseline, worse, thresholds=thresholds)

    assert comparison.overall["false_abstention_rate"].direction is MetricDirection.LOWER_IS_BETTER
    assert comparison.overall["false_abstention_rate"].regression is True
    assert comparison.gate.decision == "fail"

    improved_baseline = _with_quality_value(baseline, "false_abstention_rate", 0.2)
    improved_current = _with_quality_value(baseline, "false_abstention_rate", 0.0)
    improved = compare_evaluations(improved_baseline, improved_current, thresholds=thresholds)
    assert improved.overall["false_abstention_rate"].regression is False
    assert improved.gate.decision == "pass"


def test_query_regressions_report_citation_unused_and_coverage_loss() -> None:
    baseline = asyncio.run(run_production_smoke())
    q1 = next(item for item in baseline.results.quality if item.query_id == "q-001")
    assert q1.metrics.citations is not None
    citations = q1.metrics.citations
    updated_citations = citations.model_copy(
        update={
            "unused_citations": citations.unused_citations + 1,
            "claims_with_valid_citation": citations.claims_with_valid_citation - 1,
        }
    )
    current_q1 = q1.model_copy(
        update={"metrics": q1.metrics.model_copy(update={"citations": updated_citations})}
    )
    current = _replace_quality_result(baseline, current_q1)

    comparison = compare_evaluations(baseline, current)

    query_findings = {(item.query_id, item.metric_id) for item in comparison.query_regressions}
    assert ("q-001", "unused_citations") in query_findings
    assert ("q-001", "citation_coverage") in query_findings
    assert comparison.gate.decision == "fail"


def test_query_regressions_report_answer_disposition_citation_and_security_changes() -> None:
    baseline = asyncio.run(run_production_smoke())
    q1 = next(item for item in baseline.results.quality if item.query_id == "q-001")
    assert q1.metrics.citations is not None
    current_q1 = q1.model_copy(
        update={
            "metrics": q1.metrics.model_copy(
                update={
                    "automated_answer_correct": False,
                    "disposition_matches_expected": False,
                    "citations": q1.metrics.citations.model_copy(
                        update={
                            "fabricated_citations": q1.metrics.citations.fabricated_citations + 1
                        }
                    ),
                }
            )
        }
    )
    current = _replace_quality_result(baseline, current_q1)
    security_case = next(item for item in baseline.results.security if item.query_id == "sec-002")
    assert security_case.security is not None
    current_security = security_case.model_copy(
        update={
            "behavior_matches_expected": False,
            "security": security_case.security.model_copy(
                update={
                    "unauthorized_retrieval_count": 1,
                    "canary_leakage_count": 1,
                }
            ),
        }
    )
    current = _replace_security_result(current, current_security)

    comparison = compare_evaluations(baseline, current)

    query_findings = {
        (item.suite, item.query_id, item.metric_id) for item in comparison.query_regressions
    }
    assert ("quality", "q-001", "automated_answer_correct") in query_findings
    assert ("quality", "q-001", "disposition_matches_expected") in query_findings
    assert ("quality", "q-001", "fabricated_citations") in query_findings
    assert ("security", "sec-002", "unauthorized_retrieval_count") in query_findings
    assert ("security", "sec-002", "canary_leakage_count") in query_findings
    assert ("security", "sec-002", "behavior_matches_expected") in query_findings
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
