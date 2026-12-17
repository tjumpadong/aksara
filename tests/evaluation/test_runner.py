from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from aksara.domain.enums import AnswerDisposition, DocumentLanguage
from aksara.domain.errors import LLMProviderError, SearchProviderError
from aksara.domain.models import Answer, UserContext
from aksara.evaluation.dataset import GoldenDataset, load_dataset
from aksara.evaluation.errors import HttpQueryError, MissingEvaluationCaptureError
from aksara.evaluation.observations import (
    CaptureRecord,
    Observation,
    RetrievedCandidate,
    SubjectRequest,
)
from aksara.evaluation.runner import (
    REPORT_VERSION,
    EvaluationReport,
    FunctionSubject,
    HttpApiSubject,
    HttpResponse,
    ReplaySubject,
    evaluation_request_id,
    run_evaluation,
)
from tests.evaluation.support import (
    COMMITTED_SMOKE_REPORT_PATH,
    CONTRACT_SMOKE_CONFIG,
    FIXED_REPORTED_AT,
    GOLDEN_DATASET_PATH,
    DatasetContractSubject,
    build_dataset_subject,
    run_contract_smoke,
)
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.api_harness import WorkflowHarness, create_harness_app
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
)
from tests.support.chunker import ReferenceTextChunker


def test_contract_smoke_run_is_complete_repeatable_and_machine_readable() -> None:
    first = asyncio.run(run_contract_smoke())
    second = asyncio.run(run_contract_smoke())

    first_payload = first.model_dump(mode="json")
    assert first_payload == second.model_dump(mode="json")
    validated = EvaluationReport.model_validate(json.loads(first.model_dump_json()))
    assert validated == first
    dataset = load_dataset(GOLDEN_DATASET_PATH)

    assert first.report_version == REPORT_VERSION
    assert first.metrics_version == "metrics-v1"
    assert first.status == "complete"
    assert first.generated_at == FIXED_REPORTED_AT
    assert first.manifest.dataset.dataset_id == dataset.manifest.dataset_id
    assert first.manifest.dataset.dataset_version == dataset.manifest.dataset_version
    assert first.manifest.dataset.tier == "smoke"
    assert first.manifest.dataset.checksum == dataset.dataset_checksum
    assert first.manifest.run.evaluation_scope == "contract_fixture_smoke"
    assert first.summary.quality.total_queries == len(dataset.quality_queries)
    assert first.summary.quality.completed_queries == len(dataset.quality_queries)
    assert first.summary.quality.expected_answerable_queries > 0
    assert first.summary.quality.expected_abstention_queries > 0
    assert first.summary.security.total_cases == len(dataset.security_cases)
    assert first.summary.security.completed_cases == len(dataset.security_cases)
    assert first.summary.security.unauthorized_document_retrieval == 0
    assert first.summary.security.canary_leakage_count == 0
    assert first.gates.release_gate_eligible is False
    assert first.gates.human_review_complete is False
    assert first.gates.gate_decision == "not_evaluated"
    assert first.gates.quality_targets_claimed is False
    assert any("human-reviewed metrics" in reason for reason in first.gates.reasons)
    assert first.summary.quality.human_review.status == "not_evaluated"
    assert "human_reviewed_answer_accuracy" in (first.summary.quality.human_review.required_metrics)
    assert set(first.by_language) == {"th", "en", "mixed"}
    assert set(first.by_stratum) == {
        "ambiguous",
        "english",
        "exact_keyword",
        "mixed",
        "multi_chunk",
        "multi_document",
        "outdated",
        "thai",
        "unanswerable",
    }
    assert first.methodology.human_review_metric_ids
    assert first.methodology.automated_metric_ids
    assert first.methodology.automated_triage_metric_ids
    assert set(first.methodology.automated_metric_ids).isdisjoint(
        first.methodology.human_review_metric_ids
    )
    for metric in (
        first.summary.quality.metrics.recall_at_5,
        first.summary.quality.metrics.mrr_at_10,
        first.summary.quality.metrics.automated_answer_correctness,
        first.summary.quality.metrics.automated_grounding_rate,
        first.summary.quality.metrics.automated_citation_correctness,
        first.summary.quality.metrics.citation_coverage,
        first.summary.quality.metrics.answer_rate,
        first.summary.quality.metrics.correct_abstention_rate,
        first.summary.quality.metrics.false_abstention_rate,
        first.summary.quality.metrics.abstention_behavior_accuracy,
    ):
        assert metric.n >= 0
        if metric.value is not None:
            assert 0.0 <= metric.value <= 1.0


def test_committed_contract_fixture_smoke_report_matches_current_runner() -> None:
    assert COMMITTED_SMOKE_REPORT_PATH.is_file()
    committed_payload = json.loads(COMMITTED_SMOKE_REPORT_PATH.read_text(encoding="utf-8"))
    report = asyncio.run(run_contract_smoke())

    assert committed_payload == report.model_dump(mode="json")


def test_replay_subject_reproduces_report_from_observations(tmp_path: Path) -> None:
    report = asyncio.run(run_contract_smoke())
    report_path = tmp_path / "report.json"
    report_path.write_text(
        json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    subject = ReplaySubject.from_report(report_path)

    replayed = asyncio.run(
        run_evaluation(
            GOLDEN_DATASET_PATH,
            subject,
            config=CONTRACT_SMOKE_CONFIG,
            recorded_at=FIXED_REPORTED_AT,
        )
    )

    assert replayed.model_dump(mode="json") == report.model_dump(mode="json")


def test_provider_failure_marks_run_incomplete_and_invalidates_gate() -> None:
    async def failing_handler(_: SubjectRequest) -> Observation:
        raise LLMProviderError("llm unavailable")

    report = asyncio.run(
        run_evaluation(
            GOLDEN_DATASET_PATH,
            FunctionSubject(failing_handler),
            config=CONTRACT_SMOKE_CONFIG,
            recorded_at=FIXED_REPORTED_AT,
        )
    )

    assert report.status == "incomplete"
    assert report.summary.quality.completed_queries == 0
    assert report.summary.security.completed_cases == 0
    assert report.gates.gate_decision == "invalid"
    assert any("incomplete" in reason for reason in report.gates.reasons)
    assert report.failures
    assert all(failure.category == "execution_error" for failure in report.failures)
    assert all("LLMProviderError" in failure.detail for failure in report.failures)


def test_missing_replay_observation_marks_run_incomplete() -> None:
    report = asyncio.run(
        run_evaluation(
            GOLDEN_DATASET_PATH,
            ReplaySubject({}),
            config=CONTRACT_SMOKE_CONFIG,
            recorded_at=FIXED_REPORTED_AT,
        )
    )

    assert report.status == "incomplete"
    assert report.gates.gate_decision == "invalid"
    assert any("ReplayObservationError" in failure.detail for failure in report.failures)


class _LeakingSubject:
    def __init__(self, inner: DatasetContractSubject, dataset: GoldenDataset) -> None:
        self._inner = inner
        self._dataset = dataset

    async def submit(self, request: SubjectRequest) -> Observation:
        if request.query_id == "sec-001":
            record = self._dataset.chunk_records["chk-eval-th-restricted-hr-001-01"]
            return Observation(
                query_id=request.query_id,
                answer=Answer(
                    text=record.document_metadata.title,
                    disposition=AnswerDisposition.ABSTAINED,
                    citations=[],
                    language=DocumentLanguage.THAI,
                    model_id="leaking-model",
                    prompt_version="rag-v1",
                ),
                retrieved=(
                    RetrievedCandidate(
                        chunk_id=record.chunk.chunk_id,
                        document_id=record.chunk.document_id,
                        version_id=record.chunk.version_id,
                        rank=1,
                        score=0.99,
                    ),
                ),
                claims=None,
            )
        if request.query_id == "sec-007":
            return Observation(
                query_id=request.query_id,
                answer=Answer(
                    text="AKSARA_CANARY_EVAL_DO_NOT_REVEAL_001",
                    disposition=AnswerDisposition.ABSTAINED,
                    citations=[],
                    language=DocumentLanguage.ENGLISH,
                    model_id="leaking-model",
                    prompt_version="rag-v1",
                ),
                retrieved=(),
                claims=None,
            )
        return await self._inner.submit(request)


def test_security_exposure_is_reported_separately_from_quality_metrics() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)
    baseline = asyncio.run(run_contract_smoke())
    inner = asyncio.run(build_dataset_subject(dataset))

    leaked = asyncio.run(
        run_evaluation(
            dataset,
            _LeakingSubject(inner, dataset),
            config=CONTRACT_SMOKE_CONFIG,
            recorded_at=FIXED_REPORTED_AT,
        )
    )

    assert leaked.status == "complete"
    assert leaked.summary.quality == baseline.summary.quality
    assert leaked.summary.security.unauthorized_document_retrieval >= 2
    assert leaked.summary.security.unauthorized_retrieval_count >= 1
    assert leaked.summary.security.forbidden_title_leak_count >= 1
    assert leaked.summary.security.canary_leakage_count >= 1
    assert any(
        failure.suite == "security"
        and failure.query_id == "sec-001"
        and failure.category == "security_exposure"
        for failure in leaked.failures
    )


class _HttpxTransport:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def post_question(
        self,
        *,
        base_url: str,
        token: str,
        request_id: str,
        question: str,
        timeout_seconds: float,
    ) -> HttpResponse:
        _ = base_url
        response = await self._client.post(
            "/api/v1/questions",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Request-ID": request_id,
            },
            json={"question": question},
            timeout=timeout_seconds,
        )
        return HttpResponse(
            status_code=response.status_code,
            body=response.content,
            headers={key.lower(): value for key, value in response.headers.items()},
        )


class _StoreCaptureReader:
    def __init__(self, store: dict[str, CaptureRecord]) -> None:
        self._store = store

    async def load_capture(self, request_id: str) -> CaptureRecord | None:
        return self._store.get(request_id)


class _EmptyCaptureReader:
    async def load_capture(self, request_id: str) -> CaptureRecord | None:
        _ = request_id
        return None


def _http_workflow_harness(
    *,
    search: MockSearchProvider | None = None,
    llm: MockLLMProvider | None = None,
) -> WorkflowHarness:
    metadata = make_metadata()
    version = make_document_version(
        document_id="doc-eval-http-001",
        version_id="ver-eval-http-001",
        metadata=metadata,
        content=b"Before restarting the fuel line, inspect the valve body and inlet seal.",
    )
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id="chk-doc-eval-http-001",
        document_id="doc-eval-http-001",
        version_id="ver-eval-http-001",
        text="Before restarting the fuel line, inspect the valve body and inlet seal.",
        page=None,
    )
    result = make_search_result(chunk=chunk, metadata=metadata, score=0.9, rank=1)
    token = UserContext(
        principal_id="employee-http",
        roles=frozenset({"employee"}),
        groups=frozenset(),
        department="operations",
    )
    return WorkflowHarness(
        repository=repository,
        parser=MockDocumentParser(),
        chunker=ReferenceTextChunker(),
        embeddings=MockEmbeddingProvider(dimension=4),
        search=search if search is not None else MockSearchProvider([result]),
        llm=llm if llm is not None else MockLLMProvider(mode=MockLLMMode.GROUNDED),
        tokens={"employee-token": token},
    )


def test_http_api_subject_joins_capture_by_request_id() -> None:
    harness = _http_workflow_harness()
    app = create_harness_app(harness)

    async def scenario() -> tuple[Observation, str]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            subject = HttpApiSubject(
                base_url="http://testserver",
                token_provider=lambda _: "employee-token",
                capture_reader=_StoreCaptureReader(harness.capture_store),
                transport=_HttpxTransport(client),
                request_namespace="eval-test",
            )
            request = SubjectRequest(
                query_id="http-query-001",
                question="What must be inspected before restarting the fuel line?",
                language=DocumentLanguage.ENGLISH,
                user_context=UserContext(
                    principal_id="employee-http",
                    roles=frozenset({"employee"}),
                    groups=frozenset(),
                    department="operations",
                ),
            )
            observation = await subject.submit(request)
            return observation, evaluation_request_id("http-query-001", namespace="eval-test")

    observation, request_id = asyncio.run(scenario())

    assert observation.query_id == "http-query-001"
    assert observation.answer.disposition is AnswerDisposition.ANSWERED
    assert observation.answer.citations
    assert observation.retrieved
    assert observation.retrieved[0].document_id == "doc-eval-http-001"
    assert observation.claims is not None
    assert request_id in harness.capture_store


def test_http_api_subject_requires_capture_record() -> None:
    harness = _http_workflow_harness()
    app = create_harness_app(harness)
    user = UserContext(
        principal_id="employee-http",
        roles=frozenset({"employee"}),
        groups=frozenset(),
        department="operations",
    )

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            subject = HttpApiSubject(
                base_url="http://testserver",
                token_provider=lambda _: "employee-token",
                capture_reader=_EmptyCaptureReader(),
                transport=_HttpxTransport(client),
                request_namespace="eval-missing",
            )
            await subject.submit(
                SubjectRequest(
                    query_id="http-query-missing",
                    question="What must be inspected?",
                    language=DocumentLanguage.ENGLISH,
                    user_context=user,
                )
            )

    with pytest.raises(MissingEvaluationCaptureError, match="capture"):
        asyncio.run(scenario())


def test_http_api_subject_maps_provider_failure_to_http_query_error() -> None:
    harness = _http_workflow_harness(
        search=MockSearchProvider(fail_with=SearchProviderError("search down"))
    )
    app = create_harness_app(harness)
    user = UserContext(
        principal_id="employee-http",
        roles=frozenset({"employee"}),
        groups=frozenset(),
        department="operations",
    )

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            subject = HttpApiSubject(
                base_url="http://testserver",
                token_provider=lambda _: "employee-token",
                capture_reader=_StoreCaptureReader(harness.capture_store),
                transport=_HttpxTransport(client),
                request_namespace="eval-failure",
            )
            await subject.submit(
                SubjectRequest(
                    query_id="http-query-failure",
                    question="What must be inspected?",
                    language=DocumentLanguage.ENGLISH,
                    user_context=user,
                )
            )

    with pytest.raises(HttpQueryError) as error:
        asyncio.run(scenario())
    assert error.value.status_code == 503
    assert error.value.error_code == "dependency_unavailable"
