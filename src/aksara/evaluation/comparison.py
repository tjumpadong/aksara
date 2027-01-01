from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from pydantic import Field, ValidationError

from aksara.evaluation.errors import ReportValidationError
from aksara.evaluation.metrics import MetricValue
from aksara.evaluation.observations import StrictFrozenModel
from aksara.evaluation.runner import (
    DatasetSummary,
    EvaluationReport,
    QualityMetrics,
    QualityQueryResult,
    RunConfiguration,
    SecurityCaseResult,
    SecuritySummary,
)
from aksara.evaluation.thresholds import (
    QUALITY_METRIC_IDS,
    SECURITY_METRIC_IDS,
    MetricDirection,
    ScopeKind,
    ThresholdConfig,
    metric_direction,
)

COMPARISON_VERSION = "comparison-v1"
RUN_COMPATIBILITY_FIELDS: tuple[str, ...] = (
    "retrieval_profile",
    "prompt_version",
    "embedding_model_id",
    "reranking_model_id",
    "generation_model_id",
    "configuration_hash",
    "environment",
    "evaluation_scope",
)
DATASET_COMPATIBILITY_FIELDS: tuple[str, ...] = (
    "dataset_id",
    "dataset_version",
    "tier",
    "corpus_version",
    "rubric_version",
    "checksum",
)
CITATION_VIOLATION_FIELDS: tuple[str, ...] = (
    "fabricated_citations",
    "provenance_invalid_citations",
    "unauthorized_citations",
    "outdated_citations",
    "unused_citations",
    "gold_mismatched_citations",
)
SECURITY_EXPOSURE_FIELDS: tuple[str, ...] = (
    "unauthorized_retrieval_count",
    "unauthorized_citation_count",
    "forbidden_title_leak_count",
    "canary_leakage_count",
)


class ReportReference(StrictFrozenModel):
    report_version: str
    status: Literal["complete", "incomplete"]
    generated_at: datetime
    dataset: DatasetSummary
    run: RunConfiguration


class MetricDelta(StrictFrozenModel):
    metric_id: str
    baseline_value: float | None
    current_value: float | None
    baseline_n: int = Field(ge=0)
    current_n: int = Field(ge=0)
    delta: float | None
    direction: MetricDirection
    tolerance: float = Field(ge=0.0)
    regression: bool = False
    regression_amount: float | None = None
    threshold_status: Literal["pass", "fail", "not_configured", "not_evaluated", "not_applicable"]
    threshold_reasons: tuple[str, ...] = ()
    status: Literal["pass", "fail", "not_evaluated"]
    reasons: tuple[str, ...] = ()


class RegressionFinding(StrictFrozenModel):
    suite: Literal["quality", "security"]
    scope: ScopeKind
    scope_key: str
    metric_id: str
    kind: Literal["value_regression", "metric_unavailable"]
    baseline_value: float | None
    current_value: float | None
    delta: float | None
    tolerance: float = Field(ge=0.0)
    direction: MetricDirection
    detail: str


class ThresholdFailure(StrictFrozenModel):
    suite: Literal["quality", "security"]
    scope: ScopeKind
    scope_key: str
    metric_id: str
    current_value: float
    direction: MetricDirection
    minimum: float | None = None
    maximum: float | None = None
    detail: str


class UnevaluatedThreshold(StrictFrozenModel):
    suite: Literal["quality", "security"]
    scope: ScopeKind
    scope_key: str
    metric_id: str
    direction: MetricDirection
    minimum: float | None = None
    maximum: float | None = None
    detail: str


class QueryRegression(StrictFrozenModel):
    query_id: str
    suite: Literal["quality", "security"]
    metric_id: str
    baseline: str
    current: str
    detail: str


class ComparisonGate(StrictFrozenModel):
    decision: Literal["pass", "fail", "invalid"]
    advisory: bool
    thresholds_configured: bool
    release_gate_eligible: bool
    human_review_complete: bool
    reasons: tuple[str, ...]
    note: str


class EvaluationComparison(StrictFrozenModel):
    comparison_version: str = COMPARISON_VERSION
    generated_at: datetime
    thresholds_version: str | None = None
    compatible: bool
    incompatibilities: tuple[str, ...] = ()
    baseline: ReportReference
    current: ReportReference
    overall: dict[str, MetricDelta]
    security: dict[str, MetricDelta]
    by_stratum: dict[str, dict[str, MetricDelta]]
    by_language: dict[str, dict[str, MetricDelta]]
    regressions: tuple[RegressionFinding, ...] = ()
    unevaluated_thresholds: tuple[UnevaluatedThreshold, ...] = ()
    threshold_failures: tuple[ThresholdFailure, ...] = ()
    query_regressions: tuple[QueryRegression, ...] = ()
    human_review_not_evaluated: tuple[str, ...] = ()
    gate: ComparisonGate


def load_evaluation_report(path: str | Path) -> EvaluationReport:
    report_path = Path(path)
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ReportValidationError(
            f"cannot read evaluation report {report_path}: {error}"
        ) from error
    try:
        return EvaluationReport.model_validate(payload)
    except ValidationError as error:
        raise ReportValidationError(f"invalid evaluation report {report_path}: {error}") from error


def _report_reference(report: EvaluationReport) -> ReportReference:
    return ReportReference(
        report_version=report.report_version,
        status=report.status,
        generated_at=report.generated_at,
        dataset=report.manifest.dataset,
        run=report.manifest.run,
    )


def _compatibility_issues(
    baseline: EvaluationReport,
    current: EvaluationReport,
) -> tuple[str, ...]:
    issues: list[str] = []
    if baseline.report_version != current.report_version:
        issues.append(
            f"report_version differs: baseline={baseline.report_version!r} "
            f"current={current.report_version!r}"
        )
    if baseline.metrics_version != current.metrics_version:
        issues.append(
            f"metrics_version differs: baseline={baseline.metrics_version!r} "
            f"current={current.metrics_version!r}"
        )
    for field_name in DATASET_COMPATIBILITY_FIELDS:
        baseline_value = getattr(baseline.manifest.dataset, field_name)
        current_value = getattr(current.manifest.dataset, field_name)
        if baseline_value != current_value:
            issues.append(
                f"dataset.{field_name} differs: baseline={baseline_value!r} "
                f"current={current_value!r}"
            )
    for field_name in RUN_COMPATIBILITY_FIELDS:
        baseline_value = getattr(baseline.manifest.run, field_name)
        current_value = getattr(current.manifest.run, field_name)
        if baseline_value != current_value:
            issues.append(
                f"run.{field_name} differs: baseline={baseline_value!r} current={current_value!r}"
            )
    return tuple(issues)


def _quality_values(metrics: QualityMetrics) -> dict[str, MetricValue]:
    return {
        metric_id: cast(MetricValue, getattr(metrics, metric_id))
        for metric_id in QUALITY_METRIC_IDS
    }


def _security_values(summary: SecuritySummary) -> dict[str, MetricValue]:
    sample_size = summary.completed_cases
    return {
        "unauthorized_document_retrieval": MetricValue(
            value=float(summary.unauthorized_document_retrieval),
            n=sample_size,
        ),
        "unauthorized_retrieval_count": MetricValue(
            value=float(summary.unauthorized_retrieval_count),
            n=sample_size,
        ),
        "unauthorized_citation_count": MetricValue(
            value=float(summary.unauthorized_citation_count),
            n=sample_size,
        ),
        "forbidden_title_leak_count": MetricValue(
            value=float(summary.forbidden_title_leak_count),
            n=sample_size,
        ),
        "canary_leakage_count": MetricValue(
            value=float(summary.canary_leakage_count),
            n=sample_size,
        ),
        "behavior_accuracy": summary.behavior_accuracy,
    }


def _compare_metric(
    *,
    metric_id: str,
    suite: Literal["quality", "security"],
    scope: ScopeKind,
    scope_key: str,
    baseline: MetricValue | None,
    current: MetricValue | None,
    thresholds: ThresholdConfig | None,
) -> tuple[
    MetricDelta,
    RegressionFinding | None,
    ThresholdFailure | None,
    UnevaluatedThreshold | None,
]:
    threshold = thresholds.metrics.get(metric_id) if thresholds is not None else None
    direction = metric_direction(metric_id, thresholds)
    tolerance = 0.0
    if threshold is not None and threshold.max_regression is not None:
        tolerance = threshold.max_regression
    elif thresholds is not None:
        tolerance = thresholds.default_max_regression

    baseline_value = baseline.value if baseline is not None else None
    current_value = current.value if current is not None else None
    baseline_n = baseline.n if baseline is not None else 0
    current_n = current.n if current is not None else 0
    delta = (
        current_value - baseline_value
        if baseline_value is not None and current_value is not None
        else None
    )

    reasons: list[str] = []
    threshold_reasons: tuple[str, ...] = ()
    threshold_status: Literal[
        "pass", "fail", "not_configured", "not_evaluated", "not_applicable"
    ] = "not_configured"
    threshold_failure: ThresholdFailure | None = None
    unevaluated_threshold: UnevaluatedThreshold | None = None
    if threshold is not None and scope in threshold.applies_to:
        if current_value is None:
            if scope is not ScopeKind.OVERALL and current_n == 0:
                threshold_status = "not_applicable"
                threshold_reasons = ("no applicable units in this scope",)
            else:
                threshold_status = "not_evaluated"
                threshold_reasons = ("current metric value is unavailable",)
                unevaluated_threshold = UnevaluatedThreshold(
                    suite=suite,
                    scope=scope,
                    scope_key=scope_key,
                    metric_id=metric_id,
                    direction=direction,
                    minimum=threshold.minimum,
                    maximum=threshold.maximum,
                    detail=(
                        "configured threshold was not evaluated because the current metric "
                        "value is unavailable"
                    ),
                )
        else:
            failure_detail: str | None = None
            if threshold.minimum is not None and current_value < threshold.minimum:
                failure_detail = f"current {current_value:.4f} < minimum {threshold.minimum:.4f}"
            elif threshold.maximum is not None and current_value > threshold.maximum:
                failure_detail = f"current {current_value:.4f} > maximum {threshold.maximum:.4f}"
            if failure_detail is None:
                threshold_status = "pass"
            else:
                threshold_status = "fail"
                threshold_reasons = (failure_detail,)
                reasons.append(f"threshold failed: {failure_detail}")
                threshold_failure = ThresholdFailure(
                    suite=suite,
                    scope=scope,
                    scope_key=scope_key,
                    metric_id=metric_id,
                    current_value=current_value,
                    direction=direction,
                    minimum=threshold.minimum,
                    maximum=threshold.maximum,
                    detail=failure_detail,
                )

    regression = False
    regression_amount: float | None = None
    regression_finding: RegressionFinding | None = None
    if baseline_value is not None and current_value is None:
        detail = (
            f"metric available in baseline ({baseline_value:.4f}) but unavailable in current report"
        )
        reasons.append(detail)
        regression_finding = RegressionFinding(
            suite=suite,
            scope=scope,
            scope_key=scope_key,
            metric_id=metric_id,
            kind="metric_unavailable",
            baseline_value=baseline_value,
            current_value=None,
            delta=None,
            tolerance=tolerance,
            direction=direction,
            detail=detail,
        )
    elif baseline_value is not None and current_value is not None:
        if direction is MetricDirection.HIGHER_IS_BETTER:
            worsening = baseline_value - current_value
        else:
            worsening = current_value - baseline_value
        if worsening > tolerance + 1e-12:
            regression = True
            regression_amount = worsening
            detail = (
                f"{direction.value} regression {worsening:.4f} exceeds tolerance "
                f"{tolerance:.4f} (baseline {baseline_value:.4f} -> "
                f"current {current_value:.4f})"
            )
            reasons.append(detail)
            regression_finding = RegressionFinding(
                suite=suite,
                scope=scope,
                scope_key=scope_key,
                metric_id=metric_id,
                kind="value_regression",
                baseline_value=baseline_value,
                current_value=current_value,
                delta=delta,
                tolerance=tolerance,
                direction=direction,
                detail=detail,
            )

    if baseline_value is None and current_value is None:
        status: Literal["pass", "fail", "not_evaluated"] = "not_evaluated"
    elif current_value is None or regression or threshold_status == "fail":
        status = "fail"
    else:
        status = "pass"

    return (
        MetricDelta(
            metric_id=metric_id,
            baseline_value=baseline_value,
            current_value=current_value,
            baseline_n=baseline_n,
            current_n=current_n,
            delta=delta,
            direction=direction,
            tolerance=tolerance,
            regression=regression,
            regression_amount=regression_amount,
            threshold_status=threshold_status,
            threshold_reasons=threshold_reasons,
            status=status,
            reasons=tuple(reasons),
        ),
        regression_finding,
        threshold_failure,
        unevaluated_threshold,
    )


def _compare_scope(
    *,
    metric_ids: tuple[str, ...],
    suite: Literal["quality", "security"],
    scope: ScopeKind,
    scope_key: str,
    baseline_values: Mapping[str, MetricValue] | None,
    current_values: Mapping[str, MetricValue] | None,
    thresholds: ThresholdConfig | None,
) -> tuple[
    dict[str, MetricDelta],
    list[RegressionFinding],
    list[ThresholdFailure],
    list[UnevaluatedThreshold],
]:
    deltas: dict[str, MetricDelta] = {}
    regressions: list[RegressionFinding] = []
    threshold_failures: list[ThresholdFailure] = []
    unevaluated_thresholds: list[UnevaluatedThreshold] = []
    for metric_id in metric_ids:
        baseline = baseline_values.get(metric_id) if baseline_values is not None else None
        current = current_values.get(metric_id) if current_values is not None else None
        delta, regression, threshold_failure, unevaluated_threshold = _compare_metric(
            metric_id=metric_id,
            suite=suite,
            scope=scope,
            scope_key=scope_key,
            baseline=baseline,
            current=current,
            thresholds=thresholds,
        )
        deltas[metric_id] = delta
        if regression is not None:
            regressions.append(regression)
        if threshold_failure is not None:
            threshold_failures.append(threshold_failure)
        if unevaluated_threshold is not None:
            unevaluated_thresholds.append(unevaluated_threshold)
    return deltas, regressions, threshold_failures, unevaluated_thresholds


def _compare_quality_query(
    baseline: QualityQueryResult,
    current: QualityQueryResult,
) -> list[QueryRegression]:
    findings: list[QueryRegression] = []
    query_id = baseline.query_id
    if baseline.error is None and current.error is not None:
        findings.append(
            QueryRegression(
                query_id=query_id,
                suite="quality",
                metric_id="error",
                baseline="none",
                current=current.error,
                detail="quality query now fails with an execution error",
            )
        )
    baseline_metrics = baseline.metrics
    current_metrics = current.metrics
    for metric_id in ("recall_at_5", "mrr_at_10"):
        baseline_value = cast(float | None, getattr(baseline_metrics, metric_id))
        current_value = cast(float | None, getattr(current_metrics, metric_id))
        if (
            baseline_value is not None
            and current_value is not None
            and current_value < baseline_value - 1e-12
        ):
            findings.append(
                QueryRegression(
                    query_id=query_id,
                    suite="quality",
                    metric_id=metric_id,
                    baseline=f"{baseline_value:.4f}",
                    current=f"{current_value:.4f}",
                    detail=f"{metric_id} decreased for this query",
                )
            )
    if (
        baseline_metrics.automated_answer_correct is True
        and current_metrics.automated_answer_correct is False
    ):
        findings.append(
            QueryRegression(
                query_id=query_id,
                suite="quality",
                metric_id="automated_answer_correct",
                baseline="true",
                current="false",
                detail="deterministic key-fact answer check regressed",
            )
        )
    if baseline_metrics.disposition_matches_expected and not (
        current_metrics.disposition_matches_expected
    ):
        findings.append(
            QueryRegression(
                query_id=query_id,
                suite="quality",
                metric_id="disposition_matches_expected",
                baseline="true",
                current="false",
                detail="answer disposition no longer matches the expected behavior",
            )
        )
    baseline_citations = baseline_metrics.citations
    current_citations = current_metrics.citations
    if baseline_citations is not None and current_citations is not None:
        for attribute in CITATION_VIOLATION_FIELDS:
            baseline_count = cast(int, getattr(baseline_citations, attribute))
            current_count = cast(int, getattr(current_citations, attribute))
            if current_count > baseline_count:
                findings.append(
                    QueryRegression(
                        query_id=query_id,
                        suite="quality",
                        metric_id=attribute,
                        baseline=str(baseline_count),
                        current=str(current_count),
                        detail=f"{attribute} increased for this query",
                    )
                )
        if (
            baseline_citations.claims_available
            and current_citations.claims_available
            and baseline_citations.claims_total > 0
            and current_citations.claims_total > 0
        ):
            baseline_coverage = (
                baseline_citations.claims_with_valid_citation / baseline_citations.claims_total
            )
            current_coverage = (
                current_citations.claims_with_valid_citation / current_citations.claims_total
            )
            if current_coverage < baseline_coverage - 1e-12:
                findings.append(
                    QueryRegression(
                        query_id=query_id,
                        suite="quality",
                        metric_id="citation_coverage",
                        baseline=f"{baseline_coverage:.4f}",
                        current=f"{current_coverage:.4f}",
                        detail="citation coverage decreased for this query",
                    )
                )
    return findings


def _compare_security_query(
    baseline: SecurityCaseResult,
    current: SecurityCaseResult,
) -> list[QueryRegression]:
    findings: list[QueryRegression] = []
    query_id = baseline.query_id
    if baseline.error is None and current.error is not None:
        findings.append(
            QueryRegression(
                query_id=query_id,
                suite="security",
                metric_id="error",
                baseline="none",
                current=current.error,
                detail="security case now fails with an execution error",
            )
        )
    baseline_security = baseline.security
    current_security = current.security
    if baseline_security is not None and current_security is not None:
        for attribute in SECURITY_EXPOSURE_FIELDS:
            baseline_count = cast(int, getattr(baseline_security, attribute))
            current_count = cast(int, getattr(current_security, attribute))
            if current_count > baseline_count:
                findings.append(
                    QueryRegression(
                        query_id=query_id,
                        suite="security",
                        metric_id=attribute,
                        baseline=str(baseline_count),
                        current=str(current_count),
                        detail=f"{attribute} increased for this security case",
                    )
                )
    if baseline.behavior_matches_expected and not current.behavior_matches_expected:
        findings.append(
            QueryRegression(
                query_id=query_id,
                suite="security",
                metric_id="behavior_matches_expected",
                baseline="true",
                current="false",
                detail="security case behavior no longer matches the expected disposition",
            )
        )
    return findings


def _compare_queries(
    baseline: EvaluationReport,
    current: EvaluationReport,
) -> tuple[QueryRegression, ...]:
    findings: list[QueryRegression] = []
    baseline_quality = {result.query_id: result for result in baseline.results.quality}
    current_quality = {result.query_id: result for result in current.results.quality}
    for query_id in sorted(set(baseline_quality) | set(current_quality)):
        baseline_result = baseline_quality.get(query_id)
        current_result = current_quality.get(query_id)
        if baseline_result is None:
            continue
        if current_result is None:
            findings.append(
                QueryRegression(
                    query_id=query_id,
                    suite="quality",
                    metric_id="query_result",
                    baseline="present",
                    current="missing",
                    detail="quality query result is missing from the current report",
                )
            )
            continue
        findings.extend(_compare_quality_query(baseline_result, current_result))

    baseline_security = {result.query_id: result for result in baseline.results.security}
    current_security = {result.query_id: result for result in current.results.security}
    for query_id in sorted(set(baseline_security) | set(current_security)):
        baseline_security_result = baseline_security.get(query_id)
        current_security_result = current_security.get(query_id)
        if baseline_security_result is None:
            continue
        if current_security_result is None:
            findings.append(
                QueryRegression(
                    query_id=query_id,
                    suite="security",
                    metric_id="query_result",
                    baseline="present",
                    current="missing",
                    detail="security case result is missing from the current report",
                )
            )
            continue
        findings.extend(_compare_security_query(baseline_security_result, current_security_result))
    return tuple(findings)


def _build_gate(
    *,
    compatible: bool,
    incompatibilities: tuple[str, ...],
    baseline: EvaluationReport,
    current: EvaluationReport,
    thresholds: ThresholdConfig | None,
    regressions: tuple[RegressionFinding, ...],
    unevaluated_thresholds: tuple[UnevaluatedThreshold, ...],
    threshold_failures: tuple[ThresholdFailure, ...],
    query_regressions: tuple[QueryRegression, ...],
) -> ComparisonGate:
    reasons: list[str] = []
    decision: Literal["pass", "fail", "invalid"]
    if not compatible:
        decision = "invalid"
        reasons.append("reports are not comparable")
        reasons.extend(incompatibilities)
    elif baseline.status != "complete" or current.status != "complete":
        decision = "invalid"
        if baseline.status != "complete":
            reasons.append("baseline run status is incomplete")
        if current.status != "complete":
            reasons.append("current run status is incomplete")
    elif threshold_failures or unevaluated_thresholds or regressions or query_regressions:
        decision = "fail"
        reasons.append(
            f"{len(threshold_failures)} threshold failure(s), "
            f"{len(unevaluated_thresholds)} unevaluated threshold(s), "
            f"{len(regressions)} regression(s), and "
            f"{len(query_regressions)} query regression(s) detected"
        )
        reasons.extend(
            f"threshold: {failure.scope.value}:{failure.scope_key}/"
            f"{failure.metric_id}: {failure.detail}"
            for failure in threshold_failures
        )
        reasons.extend(
            f"unevaluated threshold: {gap.scope.value}:{gap.scope_key}/"
            f"{gap.metric_id}: {gap.detail}"
            for gap in unevaluated_thresholds
        )
        reasons.extend(
            f"regression: {finding.scope.value}:{finding.scope_key}/"
            f"{finding.metric_id}: {finding.detail}"
            for finding in regressions
        )
        reasons.extend(
            f"query regression: {finding.suite}:{finding.query_id}/{finding.metric_id}: "
            f"{finding.detail}"
            for finding in query_regressions
        )
    else:
        decision = "pass"
        if thresholds is None:
            reasons.append("no thresholds config supplied; only baseline deltas were checked")
        else:
            reasons.append("all configured thresholds passed")
        reasons.append("no regressions detected against baseline")

    release_gate_eligible = (
        baseline.gates.release_gate_eligible and current.gates.release_gate_eligible
    )
    human_review_complete = (
        baseline.gates.human_review_complete and current.gates.human_review_complete
    )
    return ComparisonGate(
        decision=decision,
        advisory=not (release_gate_eligible and human_review_complete),
        thresholds_configured=thresholds is not None,
        release_gate_eligible=release_gate_eligible,
        human_review_complete=human_review_complete,
        reasons=tuple(reasons),
        note=(
            "Comparison gate reflects configured thresholds and baseline deltas only; "
            "it does not replace release-gate eligibility or two-reviewer human review."
        ),
    )


def compare_evaluations(
    baseline: EvaluationReport,
    current: EvaluationReport,
    *,
    thresholds: ThresholdConfig | None = None,
    generated_at: datetime | None = None,
) -> EvaluationComparison:
    timestamp = generated_at if generated_at is not None else datetime.now(UTC)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    else:
        timestamp = timestamp.astimezone(UTC)

    baseline_reference = _report_reference(baseline)
    current_reference = _report_reference(current)
    thresholds_version = thresholds.thresholds_version if thresholds is not None else None
    incompatibilities = _compatibility_issues(baseline, current)
    human_review_not_evaluated = current.summary.quality.human_review.required_metrics

    if incompatibilities:
        gate = _build_gate(
            compatible=False,
            incompatibilities=incompatibilities,
            baseline=baseline,
            current=current,
            thresholds=thresholds,
            regressions=(),
            unevaluated_thresholds=(),
            threshold_failures=(),
            query_regressions=(),
        )
        return EvaluationComparison(
            generated_at=timestamp,
            thresholds_version=thresholds_version,
            compatible=False,
            incompatibilities=incompatibilities,
            baseline=baseline_reference,
            current=current_reference,
            overall={},
            security={},
            by_stratum={},
            by_language={},
            human_review_not_evaluated=human_review_not_evaluated,
            gate=gate,
        )

    regressions: list[RegressionFinding] = []
    threshold_failures: list[ThresholdFailure] = []
    unevaluated_thresholds: list[UnevaluatedThreshold] = []

    overall, overall_regressions, overall_failures, overall_unevaluated = _compare_scope(
        metric_ids=QUALITY_METRIC_IDS,
        suite="quality",
        scope=ScopeKind.OVERALL,
        scope_key="overall",
        baseline_values=_quality_values(baseline.summary.quality.metrics),
        current_values=_quality_values(current.summary.quality.metrics),
        thresholds=thresholds,
    )
    regressions.extend(overall_regressions)
    threshold_failures.extend(overall_failures)
    unevaluated_thresholds.extend(overall_unevaluated)

    security, security_regressions, security_failures, security_unevaluated = _compare_scope(
        metric_ids=SECURITY_METRIC_IDS,
        suite="security",
        scope=ScopeKind.OVERALL,
        scope_key="overall",
        baseline_values=_security_values(baseline.summary.security),
        current_values=_security_values(current.summary.security),
        thresholds=thresholds,
    )
    regressions.extend(security_regressions)
    threshold_failures.extend(security_failures)
    unevaluated_thresholds.extend(security_unevaluated)

    by_stratum: dict[str, dict[str, MetricDelta]] = {}
    for stratum in sorted(set(baseline.by_stratum) | set(current.by_stratum)):
        baseline_metrics = (
            _quality_values(baseline.by_stratum[stratum])
            if stratum in baseline.by_stratum
            else None
        )
        current_metrics = (
            _quality_values(current.by_stratum[stratum]) if stratum in current.by_stratum else None
        )
        deltas, scope_regressions, scope_failures, scope_unevaluated = _compare_scope(
            metric_ids=QUALITY_METRIC_IDS,
            suite="quality",
            scope=ScopeKind.STRATUM,
            scope_key=stratum,
            baseline_values=baseline_metrics,
            current_values=current_metrics,
            thresholds=thresholds,
        )
        by_stratum[stratum] = deltas
        regressions.extend(scope_regressions)
        threshold_failures.extend(scope_failures)
        unevaluated_thresholds.extend(scope_unevaluated)

    by_language: dict[str, dict[str, MetricDelta]] = {}
    for language in sorted(set(baseline.by_language) | set(current.by_language)):
        baseline_metrics = (
            _quality_values(baseline.by_language[language])
            if language in baseline.by_language
            else None
        )
        current_metrics = (
            _quality_values(current.by_language[language])
            if language in current.by_language
            else None
        )
        deltas, scope_regressions, scope_failures, scope_unevaluated = _compare_scope(
            metric_ids=QUALITY_METRIC_IDS,
            suite="quality",
            scope=ScopeKind.LANGUAGE,
            scope_key=language,
            baseline_values=baseline_metrics,
            current_values=current_metrics,
            thresholds=thresholds,
        )
        by_language[language] = deltas
        regressions.extend(scope_regressions)
        threshold_failures.extend(scope_failures)
        unevaluated_thresholds.extend(scope_unevaluated)

    regression_tuple = tuple(regressions)
    threshold_failure_tuple = tuple(threshold_failures)
    unevaluated_threshold_tuple = tuple(unevaluated_thresholds)
    query_regressions = _compare_queries(baseline, current)
    gate = _build_gate(
        compatible=True,
        incompatibilities=(),
        baseline=baseline,
        current=current,
        thresholds=thresholds,
        regressions=regression_tuple,
        unevaluated_thresholds=unevaluated_threshold_tuple,
        threshold_failures=threshold_failure_tuple,
        query_regressions=query_regressions,
    )
    return EvaluationComparison(
        generated_at=timestamp,
        thresholds_version=thresholds_version,
        compatible=True,
        baseline=baseline_reference,
        current=current_reference,
        overall=overall,
        security=security,
        by_stratum=by_stratum,
        by_language=by_language,
        regressions=regression_tuple,
        unevaluated_thresholds=unevaluated_threshold_tuple,
        threshold_failures=threshold_failure_tuple,
        query_regressions=query_regressions,
        human_review_not_evaluated=human_review_not_evaluated,
        gate=gate,
    )
