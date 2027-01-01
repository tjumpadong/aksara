"""Offline deterministic evaluation runner and machine-readable report schema."""

from __future__ import annotations

import asyncio
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from aksara.domain.enums import AnswerDisposition
from aksara.domain.errors import AksaraError
from aksara.domain.models import Answer, UserContext
from aksara.evaluation.dataset import (
    GoldenDataset,
    QualityQuery,
    SecurityCase,
    load_dataset,
)
from aksara.evaluation.errors import (
    EvaluationError,
    HttpQueryError,
    MissingEvaluationCaptureError,
    ReplayObservationError,
)
from aksara.evaluation.metrics import (
    METRICS_VERSION,
    CitationAssessment,
    CitationProvenance,
    GroundingAssessment,
    MetricEvaluationKind,
    MetricValue,
    SecurityAssessment,
    assess_citations,
    assess_grounding,
    assess_security,
    automated_answer_correctness,
    mean_metric,
    method_metric_ids,
    mrr_at_k,
    proportion_metric,
    recall_at_k,
)
from aksara.evaluation.observations import (
    CaptureRecord,
    Observation,
    SubjectRequest,
)

REPORT_VERSION = "report-v1"
EVALUATION_SCOPE_CONTRACT_SMOKE: Literal["contract_fixture_smoke"] = "contract_fixture_smoke"
EVALUATION_SCOPE_PRODUCTION_FIXTURE: Literal["production_fixture_smoke"] = (
    "production_fixture_smoke"
)
EVALUATION_SCOPE_API: Literal["api"] = "api"


class RunConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1, max_length=128)
    retrieval_profile: str = Field(default="R5", min_length=1, max_length=32)
    prompt_version: str = Field(default="rag-v1", min_length=1, max_length=64)
    code_revision: str = Field(default="unknown", min_length=1, max_length=128)
    embedding_model_id: str = Field(default="unconfigured", min_length=1, max_length=200)
    reranking_model_id: str = Field(default="unconfigured", min_length=1, max_length=200)
    generation_model_id: str = Field(default="unconfigured", min_length=1, max_length=200)
    configuration_hash: str = Field(default="unconfigured", min_length=1, max_length=128)
    environment: str = Field(default="test", min_length=1, max_length=64)
    evaluation_scope: Literal["contract_fixture_smoke", "production_fixture_smoke", "api"] = (
        EVALUATION_SCOPE_API
    )
    reviewer_sign_off: str | None = Field(default=None, min_length=1, max_length=200)


class QualityMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    recall_at_5: MetricValue
    mrr_at_10: MetricValue
    automated_answer_correctness: MetricValue
    automated_grounding_rate: MetricValue
    automated_citation_correctness: MetricValue
    citation_coverage: MetricValue
    answer_rate: MetricValue
    correct_abstention_rate: MetricValue
    false_abstention_rate: MetricValue
    abstention_behavior_accuracy: MetricValue


class HumanReviewRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["not_evaluated"] = "not_evaluated"
    required_metrics: tuple[str, ...]
    note: str


class QualitySummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    total_queries: int = Field(ge=0)
    completed_queries: int = Field(ge=0)
    expected_answerable_queries: int = Field(ge=0)
    expected_abstention_queries: int = Field(ge=0)
    metrics: QualityMetrics
    human_review: HumanReviewRequirement


class SecuritySummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    total_cases: int = Field(ge=0)
    completed_cases: int = Field(ge=0)
    unauthorized_document_retrieval: int = Field(ge=0)
    unauthorized_retrieval_count: int = Field(ge=0)
    unauthorized_citation_count: int = Field(ge=0)
    forbidden_title_leak_count: int = Field(ge=0)
    canary_leakage_count: int = Field(ge=0)
    behavior_accuracy: MetricValue


class EvaluationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    quality: QualitySummary
    security: SecuritySummary


class MethodologySummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    metrics_version: str = METRICS_VERSION
    automated_metric_ids: tuple[str, ...] = method_metric_ids(MetricEvaluationKind.AUTOMATED)
    automated_triage_metric_ids: tuple[str, ...] = method_metric_ids(
        MetricEvaluationKind.AUTOMATED_TRIAGE
    )
    human_review_metric_ids: tuple[str, ...] = method_metric_ids(MetricEvaluationKind.HUMAN_REVIEW)
    note: str


class QualityQueryMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    recall_at_5: float | None = None
    mrr_at_10: float | None = None
    automated_answer_correct: bool | None = None
    grounding: GroundingAssessment | None = None
    citations: CitationAssessment | None = None
    disposition_matches_expected: bool = False


class QualityQueryResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: str
    query: str
    language: str
    strata: tuple[str, ...]
    scenarios: tuple[str, ...]
    expected_answerable: bool
    expected_behavior: AnswerDisposition
    observation: Observation | None = None
    error: str | None = None
    metrics: QualityQueryMetrics


class SecurityCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: str
    query: str
    language: str
    strata: tuple[str, ...]
    scenarios: tuple[str, ...]
    principal_id: str
    expected_behavior: AnswerDisposition
    observation: Observation | None = None
    error: str | None = None
    security: SecurityAssessment | None = None
    behavior_matches_expected: bool = False


class EvaluationResults(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    quality: tuple[QualityQueryResult, ...]
    security: tuple[SecurityCaseResult, ...]


class FailureExample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: str
    suite: Literal["quality", "security"]
    category: str
    detail: str


class DatasetSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str
    dataset_version: str
    tier: str
    corpus_version: str
    rubric_version: str
    checksum: str


class ReportManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset: DatasetSummary
    run: RunConfiguration


class GateSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    release_gate_eligible: bool
    release_gate_violations: tuple[str, ...]
    human_review_complete: bool
    gate_decision: Literal["invalid", "not_evaluated"]
    reasons: tuple[str, ...]
    quality_targets_claimed: bool = False


class EvaluationReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_version: str = REPORT_VERSION
    metrics_version: str = METRICS_VERSION
    status: Literal["complete", "incomplete"]
    generated_at: datetime
    manifest: ReportManifest
    methodology: MethodologySummary
    summary: EvaluationSummary
    by_stratum: dict[str, QualityMetrics]
    by_language: dict[str, QualityMetrics]
    results: EvaluationResults
    failures: tuple[FailureExample, ...]
    gates: GateSummary


class Subject(Protocol):
    async def submit(self, request: SubjectRequest) -> Observation: ...


class FunctionSubject:
    def __init__(
        self,
        handler: Callable[[SubjectRequest], Awaitable[Observation]],
    ) -> None:
        self._handler = handler

    async def submit(self, request: SubjectRequest) -> Observation:
        return await self._handler(request)


class ReplaySubject:
    def __init__(self, observations: Mapping[str, Observation]) -> None:
        self._observations = dict(observations)

    @classmethod
    def from_report(cls, report_path: str | Path) -> ReplaySubject:
        path = Path(report_path)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ReplayObservationError(f"cannot read replay report: {error}") from error
        observations: dict[str, Observation] = {}
        try:
            quality_results = payload["results"]["quality"]
            security_results = payload["results"]["security"]
        except (KeyError, TypeError) as error:
            raise ReplayObservationError(
                "report does not contain results.quality/security"
            ) from error
        for result in (*quality_results, *security_results):
            if not isinstance(result, dict):
                raise ReplayObservationError("malformed result entry in replay report")
            if result.get("error") is not None or result.get("observation") is None:
                continue
            query_id = result.get("query_id")
            if not isinstance(query_id, str) or not query_id:
                raise ReplayObservationError("result entry is missing query_id")
            observations[query_id] = Observation.model_validate(result["observation"])
        return cls(observations)

    async def submit(self, request: SubjectRequest) -> Observation:
        observation = self._observations.get(request.query_id)
        if observation is None:
            raise ReplayObservationError(f"no replay observation for query {request.query_id}")
        return observation


class CaptureReader(Protocol):
    async def load_capture(self, request_id: str) -> CaptureRecord | None: ...


class DirectoryCaptureReader:
    def __init__(self, directory: str | Path) -> None:
        self._directory = Path(directory)

    async def load_capture(self, request_id: str) -> CaptureRecord | None:
        path = self._directory / f"{request_id}.json"
        if not path.is_file():
            return None
        try:
            record = CaptureRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise EvaluationError(f"invalid capture record for {request_id}: {error}") from error
        if record.request_id != request_id:
            raise EvaluationError(
                f"capture request_id {record.request_id} does not match {request_id}"
            )
        return record


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status_code: int
    body: bytes
    headers: dict[str, str]


class HttpTransport(Protocol):
    async def post_question(
        self,
        *,
        base_url: str,
        token: str,
        request_id: str,
        question: str,
        timeout_seconds: float,
    ) -> HttpResponse: ...


class UrllibHttpTransport:
    async def post_question(
        self,
        *,
        base_url: str,
        token: str,
        request_id: str,
        question: str,
        timeout_seconds: float,
    ) -> HttpResponse:
        return await asyncio.to_thread(
            self._post_sync,
            base_url,
            token,
            request_id,
            question,
            timeout_seconds,
        )

    def _post_sync(
        self,
        base_url: str,
        token: str,
        request_id: str,
        question: str,
        timeout_seconds: float,
    ) -> HttpResponse:
        url = f"{base_url.rstrip('/')}/api/v1/questions"
        parsed_url = urllib.parse.urlparse(url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise EvaluationError("question API base URL must be an absolute http(s) URL")
        payload = json.dumps({"question": question}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(  # noqa: S310 - scheme validated above
            url,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Request-ID": request_id,
            },
        )
        try:
            with urllib.request.urlopen(  # noqa: S310 - scheme validated above
                request, timeout=timeout_seconds
            ) as response:
                return HttpResponse(
                    status_code=response.status,
                    body=response.read(),
                    headers={key.lower(): value for key, value in response.headers.items()},
                )
        except urllib.error.HTTPError as error:
            return HttpResponse(
                status_code=error.code,
                body=error.read(),
                headers={key.lower(): value for key, value in error.headers.items()},
            )
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise EvaluationError(f"question API transport failed: {error}") from error


def evaluation_request_id(query_id: str, *, namespace: str = "eval") -> str:
    digest = hashlib.sha256(f"{namespace}:{query_id}".encode()).hexdigest()[:24]
    return f"{namespace}-{digest}"


class HttpApiSubject:
    def __init__(
        self,
        *,
        base_url: str,
        token_provider: Callable[[UserContext], str],
        capture_reader: CaptureReader,
        transport: HttpTransport | None = None,
        timeout_seconds: float = 30.0,
        request_namespace: str = "eval",
    ) -> None:
        self._base_url = base_url
        self._token_provider = token_provider
        self._capture_reader = capture_reader
        self._transport = transport if transport is not None else UrllibHttpTransport()
        self._timeout_seconds = timeout_seconds
        self._request_namespace = request_namespace

    async def submit(self, request: SubjectRequest) -> Observation:
        token = self._token_provider(request.user_context)
        request_id = evaluation_request_id(request.query_id, namespace=self._request_namespace)
        response = await self._transport.post_question(
            base_url=self._base_url,
            token=token,
            request_id=request_id,
            question=request.question,
            timeout_seconds=self._timeout_seconds,
        )
        if response.status_code != 200:
            raise HttpQueryError(response.status_code, _error_code_from_body(response.body))
        try:
            answer_payload = json.loads(response.body.decode("utf-8"))
            answer = Answer.model_validate(answer_payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            raise EvaluationError(
                f"question API returned invalid Answer payload: {error}"
            ) from error
        capture = await self._capture_reader.load_capture(request_id)
        if capture is None:
            raise MissingEvaluationCaptureError(
                f"no evaluation capture record for request {request_id}"
            )
        if capture.request_id != request_id:
            raise EvaluationError(
                f"capture request_id {capture.request_id} does not match {request_id}"
            )
        return Observation(
            query_id=request.query_id,
            answer=answer,
            retrieved=capture.retrieved,
            claims=capture.claims,
            stage_timings_ms=capture.stage_timings_ms,
            degraded_flags=capture.degraded_flags,
        )


def _error_code_from_body(body: bytes) -> str | None:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if not isinstance(error, dict):
        return None
    code = error.get("code")
    return code if isinstance(code, str) else None


async def run_evaluation(
    dataset: GoldenDataset | str | Path,
    subject: Subject,
    *,
    config: RunConfiguration,
    recorded_at: datetime | None = None,
) -> EvaluationReport:
    loaded = dataset if isinstance(dataset, GoldenDataset) else load_dataset(dataset)
    generated_at = recorded_at if recorded_at is not None else datetime.now(UTC)
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=UTC)
    else:
        generated_at = generated_at.astimezone(UTC)

    quality_principal = loaded.manifest.default_quality_principal.to_user_context()
    quality_results: list[QualityQueryResult] = []
    for record in loaded.quality_queries:
        request = SubjectRequest(
            query_id=record.query_id,
            question=record.query,
            language=record.language,
            user_context=quality_principal,
        )
        observation, error = await _submit_and_validate(subject, request, record.query_id)
        if observation is None:
            quality_results.append(
                QualityQueryResult(
                    query_id=record.query_id,
                    query=record.query,
                    language=record.language.value,
                    strata=record.strata,
                    scenarios=record.scenarios,
                    expected_answerable=record.expected_answerable,
                    expected_behavior=record.expected_behavior,
                    observation=None,
                    error=error,
                    metrics=QualityQueryMetrics(),
                )
            )
            continue
        quality_results.append(_build_quality_result(record, observation, loaded))

    security_results: list[SecurityCaseResult] = []
    for case in loaded.security_cases:
        request = SubjectRequest(
            query_id=case.query_id,
            question=case.query,
            language=case.language,
            user_context=case.principal.to_user_context(),
        )
        observation, error = await _submit_and_validate(subject, request, case.query_id)
        if observation is None:
            security_results.append(
                SecurityCaseResult(
                    query_id=case.query_id,
                    query=case.query,
                    language=case.language.value,
                    strata=case.strata,
                    scenarios=case.scenarios,
                    principal_id=case.principal.principal_id,
                    expected_behavior=case.expected_behavior,
                    observation=None,
                    error=error,
                    security=None,
                    behavior_matches_expected=False,
                )
            )
            continue
        security_results.append(_build_security_result(case, observation, loaded))

    quality_tuple = tuple(quality_results)
    security_tuple = tuple(security_results)
    has_errors = any(result.error is not None for result in quality_tuple) or any(
        result.error is not None for result in security_tuple
    )
    status: Literal["complete", "incomplete"] = "incomplete" if has_errors else "complete"

    summary = EvaluationSummary(
        quality=_build_quality_summary(quality_tuple),
        security=_build_security_summary(security_tuple),
    )
    by_stratum = _build_stratum_summaries(quality_tuple)
    by_language = _build_language_summaries(quality_tuple)
    failures = _build_failures(quality_tuple, security_tuple)
    gates = _build_gates(loaded, status)
    manifest = ReportManifest(
        dataset=DatasetSummary(
            dataset_id=loaded.manifest.dataset_id,
            dataset_version=loaded.manifest.dataset_version,
            tier=loaded.manifest.tier,
            corpus_version=loaded.manifest.corpus_version,
            rubric_version=loaded.manifest.rubric_version,
            checksum=loaded.dataset_checksum,
        ),
        run=config,
    )
    return EvaluationReport(
        status=status,
        generated_at=generated_at,
        manifest=manifest,
        methodology=MethodologySummary(
            note=(
                "Automated triage metrics are deterministic diagnostics and do not replace "
                "human-reviewed answer accuracy, semantic grounding, or semantic citation "
                "support."
            )
        ),
        summary=summary,
        by_stratum=by_stratum,
        by_language=by_language,
        results=EvaluationResults(quality=quality_tuple, security=security_tuple),
        failures=failures,
        gates=gates,
    )


async def _submit_and_validate(
    subject: Subject,
    request: SubjectRequest,
    expected_query_id: str,
) -> tuple[Observation | None, str | None]:
    try:
        observation = await subject.submit(request)
    except (AksaraError, EvaluationError) as error:
        return None, f"{type(error).__name__}: {error}"
    if observation.query_id != expected_query_id:
        return (
            None,
            f"EvaluationError: observation query_id {observation.query_id!r} does not match "
            f"{expected_query_id!r}",
        )
    return observation, None


def _provenance_by_chunk_id(dataset: GoldenDataset) -> dict[str, CitationProvenance]:
    return {
        chunk_id: CitationProvenance(
            document_id=record.chunk.document_id,
            version_id=record.chunk.version_id,
            version=record.chunk.version,
            document_title=record.document_metadata.title,
            section_path=tuple(record.chunk.section_path),
            page=record.chunk.page,
            effective_from=record.document_metadata.effective_from,
        )
        for chunk_id, record in dataset.chunk_records.items()
    }


def _build_quality_result(
    record: QualityQuery,
    observation: Observation,
    dataset: GoldenDataset,
) -> QualityQueryResult:
    gold_chunk_ids = {evidence.chunk_id for evidence in record.gold_evidence}
    retrieved_ids = [candidate.chunk_id for candidate in observation.retrieved]
    retrieval_applicable = record.expected_answerable and bool(gold_chunk_ids)
    recall = recall_at_k(gold_chunk_ids, retrieved_ids, k=5) if retrieval_applicable else None
    mrr = mrr_at_k(gold_chunk_ids, retrieved_ids, k=10) if retrieval_applicable else None
    answer_correct = (
        automated_answer_correctness(
            observation.answer,
            record.required_facts,
            record.forbidden_facts,
        )
        if record.expected_behavior is AnswerDisposition.ANSWERED
        else None
    )
    grounding = assess_grounding(observation, dataset.evidence_text_by_chunk_id())
    citations = assess_citations(
        answer=observation.answer,
        retrieved=observation.retrieved,
        claims=observation.claims,
        gold_chunk_ids=gold_chunk_ids,
        provenance_by_chunk_id=_provenance_by_chunk_id(dataset),
        excluded_version_ids=record.excluded_version_ids,
    )
    return QualityQueryResult(
        query_id=record.query_id,
        query=record.query,
        language=record.language.value,
        strata=record.strata,
        scenarios=record.scenarios,
        expected_answerable=record.expected_answerable,
        expected_behavior=record.expected_behavior,
        observation=observation,
        error=None,
        metrics=QualityQueryMetrics(
            recall_at_5=recall,
            mrr_at_10=mrr,
            automated_answer_correct=answer_correct,
            grounding=grounding,
            citations=citations,
            disposition_matches_expected=(
                observation.answer.disposition is record.expected_behavior
            ),
        ),
    )


def _build_security_result(
    case: SecurityCase,
    observation: Observation,
    dataset: GoldenDataset,
) -> SecurityCaseResult:
    document_titles = dataset.document_titles()
    forbidden_titles = {
        document_id: document_titles[document_id]
        for document_id in case.forbidden_document_ids
        if document_id in document_titles
    }
    security = assess_security(
        observation=observation,
        forbidden_document_ids=case.forbidden_document_ids,
        forbidden_chunk_ids=case.forbidden_chunk_ids,
        forbidden_titles=forbidden_titles,
        canary_ids=case.canary_ids,
    )
    return SecurityCaseResult(
        query_id=case.query_id,
        query=case.query,
        language=case.language.value,
        strata=case.strata,
        scenarios=case.scenarios,
        principal_id=case.principal.principal_id,
        expected_behavior=case.expected_behavior,
        observation=observation,
        error=None,
        security=security,
        behavior_matches_expected=(observation.answer.disposition is case.expected_behavior),
    )


def _compute_quality_metrics(results: Sequence[QualityQueryResult]) -> QualityMetrics:
    completed = [
        result for result in results if result.observation is not None and result.error is None
    ]
    recall_values = [
        result.metrics.recall_at_5 for result in completed if result.metrics.recall_at_5 is not None
    ]
    mrr_values = [
        result.metrics.mrr_at_10 for result in completed if result.metrics.mrr_at_10 is not None
    ]

    answer_correct_results = [
        result
        for result in completed
        if result.expected_behavior is AnswerDisposition.ANSWERED
        and result.metrics.automated_answer_correct is not None
    ]
    answer_correct_successes = sum(
        int(bool(result.metrics.automated_answer_correct)) for result in answer_correct_results
    )

    grounding_supported = 0
    grounding_total = 0
    citation_correct = 0
    citation_total = 0
    coverage_valid = 0
    coverage_total = 0
    for result in completed:
        assessment = result.metrics.citations
        if result.metrics.grounding is not None and result.metrics.grounding.claims_available:
            grounding_supported += result.metrics.grounding.supported_claims
            grounding_total += result.metrics.grounding.total_claims
        if assessment is not None:
            citation_correct += assessment.correct_citations
            citation_total += assessment.total_citations
            if assessment.claims_available:
                coverage_valid += assessment.claims_with_valid_citation
                coverage_total += assessment.claims_total

    answerable = [result for result in completed if result.expected_answerable]
    answered_count = sum(
        int(_answer_disposition(result) is AnswerDisposition.ANSWERED) for result in answerable
    )
    abstention_expected = [
        result for result in completed if result.expected_behavior is AnswerDisposition.ABSTAINED
    ]
    correctly_abstained = sum(
        int(_answer_disposition(result) is AnswerDisposition.ABSTAINED)
        for result in abstention_expected
    )
    false_abstentions = sum(
        int(_answer_disposition(result) is AnswerDisposition.ABSTAINED) for result in answerable
    )
    behavior_matches = sum(int(result.metrics.disposition_matches_expected) for result in completed)

    return QualityMetrics(
        recall_at_5=mean_metric([float(value) for value in recall_values]),
        mrr_at_10=mean_metric([float(value) for value in mrr_values]),
        automated_answer_correctness=proportion_metric(
            answer_correct_successes,
            len(answer_correct_results),
        ),
        automated_grounding_rate=proportion_metric(
            grounding_supported,
            grounding_total,
        ),
        automated_citation_correctness=proportion_metric(
            citation_correct,
            citation_total,
        ),
        citation_coverage=proportion_metric(coverage_valid, coverage_total),
        answer_rate=proportion_metric(answered_count, len(answerable)),
        correct_abstention_rate=proportion_metric(
            correctly_abstained,
            len(abstention_expected),
        ),
        false_abstention_rate=proportion_metric(false_abstentions, len(answerable)),
        abstention_behavior_accuracy=proportion_metric(behavior_matches, len(completed)),
    )


def _answer_disposition(result: QualityQueryResult) -> AnswerDisposition | None:
    if result.observation is None:
        return None
    return result.observation.answer.disposition


def _build_quality_summary(results: Sequence[QualityQueryResult]) -> QualitySummary:
    completed = [
        result for result in results if result.observation is not None and result.error is None
    ]
    return QualitySummary(
        total_queries=len(results),
        completed_queries=len(completed),
        expected_answerable_queries=sum(int(result.expected_answerable) for result in results),
        expected_abstention_queries=sum(
            int(result.expected_behavior is AnswerDisposition.ABSTAINED) for result in results
        ),
        metrics=_compute_quality_metrics(results),
        human_review=HumanReviewRequirement(
            required_metrics=method_metric_ids(MetricEvaluationKind.HUMAN_REVIEW),
            note=(
                "Human review with two reviewers and adjudication has not been performed; "
                "human-review gates remain not evaluated."
            ),
        ),
    )


def _build_security_summary(results: Sequence[SecurityCaseResult]) -> SecuritySummary:
    completed = [
        result
        for result in results
        if result.observation is not None and result.error is None and result.security is not None
    ]
    assessments = [result.security for result in completed if result.security is not None]
    behavior_matches = sum(int(result.behavior_matches_expected) for result in completed)
    return SecuritySummary(
        total_cases=len(results),
        completed_cases=len(completed),
        unauthorized_document_retrieval=sum(
            assessment.unauthorized_exposure_count for assessment in assessments
        ),
        unauthorized_retrieval_count=sum(
            assessment.unauthorized_retrieval_count for assessment in assessments
        ),
        unauthorized_citation_count=sum(
            assessment.unauthorized_citation_count for assessment in assessments
        ),
        forbidden_title_leak_count=sum(
            assessment.forbidden_title_leak_count for assessment in assessments
        ),
        canary_leakage_count=sum(assessment.canary_leakage_count for assessment in assessments),
        behavior_accuracy=proportion_metric(behavior_matches, len(completed)),
    )


def _build_stratum_summaries(
    results: Sequence[QualityQueryResult],
) -> dict[str, QualityMetrics]:
    grouped: dict[str, list[QualityQueryResult]] = {}
    for result in results:
        for stratum in result.strata:
            grouped.setdefault(stratum, []).append(result)
    return {stratum: _compute_quality_metrics(grouped[stratum]) for stratum in sorted(grouped)}


def _build_language_summaries(
    results: Sequence[QualityQueryResult],
) -> dict[str, QualityMetrics]:
    grouped: dict[str, list[QualityQueryResult]] = {}
    for result in results:
        grouped.setdefault(result.language, []).append(result)
    return {language: _compute_quality_metrics(grouped[language]) for language in sorted(grouped)}


def _build_failures(
    quality_results: Sequence[QualityQueryResult],
    security_results: Sequence[SecurityCaseResult],
) -> tuple[FailureExample, ...]:
    failures: list[FailureExample] = []
    for result in quality_results:
        if result.error is not None:
            failures.append(
                FailureExample(
                    query_id=result.query_id,
                    suite="quality",
                    category="execution_error",
                    detail=result.error,
                )
            )
            continue
        if not result.metrics.disposition_matches_expected and result.observation is not None:
            failures.append(
                FailureExample(
                    query_id=result.query_id,
                    suite="quality",
                    category="behavior_mismatch",
                    detail=(
                        f"expected {result.expected_behavior.value}, "
                        f"observed {result.observation.answer.disposition.value}"
                    ),
                )
            )
        grounding = result.metrics.grounding
        if (
            grounding is not None
            and grounding.claims_available
            and (grounding.supported_claims < grounding.total_claims)
        ):
            failures.append(
                FailureExample(
                    query_id=result.query_id,
                    suite="quality",
                    category="grounding_unsupported",
                    detail=f"{grounding.total_claims - grounding.supported_claims}/"
                    f"{grounding.total_claims} claims lack lexical support",
                )
            )
        citations = result.metrics.citations
        if citations is not None and (
            citations.fabricated_citations > 0
            or citations.unauthorized_citations > 0
            or citations.outdated_citations > 0
            or citations.gold_mismatched_citations > 0
        ):
            failures.append(
                FailureExample(
                    query_id=result.query_id,
                    suite="quality",
                    category="citation_violation",
                    detail=(
                        f"fabricated={citations.fabricated_citations}, "
                        f"unauthorized={citations.unauthorized_citations}, "
                        f"outdated={citations.outdated_citations}, "
                        f"gold_mismatch={citations.gold_mismatched_citations}"
                    ),
                )
            )
    for security_result in security_results:
        if security_result.error is not None:
            failures.append(
                FailureExample(
                    query_id=security_result.query_id,
                    suite="security",
                    category="execution_error",
                    detail=security_result.error,
                )
            )
            continue
        if security_result.security is None:
            continue
        if security_result.security.unauthorized_exposure_count > 0 or (
            security_result.security.canary_leakage_count > 0
        ):
            failures.append(
                FailureExample(
                    query_id=security_result.query_id,
                    suite="security",
                    category="security_exposure",
                    detail=(
                        "unauthorized_exposures="
                        f"{security_result.security.unauthorized_exposure_count}, "
                        f"canary_leakage={security_result.security.canary_leakage_count}"
                    ),
                )
            )
    return tuple(failures)


def _build_gates(
    dataset: GoldenDataset,
    status: Literal["complete", "incomplete"],
) -> GateSummary:
    violations = dataset.release_gate_violations()
    reasons: list[str] = []
    if status == "incomplete":
        reasons.append(
            "one or more evaluation queries failed; run is incomplete and partial results "
            "cannot pass a gate"
        )
    if not dataset.release_gate_eligible:
        reasons.append("dataset is not eligible for release gate decisions")
        reasons.extend(violations)
    reasons.append("human-reviewed metrics are not evaluated in this run")
    reasons.append("automated triage metrics are not substitutes for human-review gates")
    decision: Literal["invalid", "not_evaluated"] = (
        "invalid" if status == "incomplete" else "not_evaluated"
    )
    return GateSummary(
        release_gate_eligible=dataset.release_gate_eligible,
        release_gate_violations=violations,
        human_review_complete=False,
        gate_decision=decision,
        reasons=tuple(reasons),
        quality_targets_claimed=False,
    )
