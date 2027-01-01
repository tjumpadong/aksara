from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from aksara.domain.enums import AnswerDisposition
from aksara.domain.models import SearchResult
from aksara.evaluation.dataset import GoldenDataset, load_dataset
from aksara.evaluation.observations import (
    ClaimObservation,
    Observation,
    RetrievedCandidate,
    SubjectRequest,
)
from aksara.evaluation.runner import EvaluationReport, RunConfiguration, run_evaluation
from aksara.generation.config import RagConfig
from aksara.generation.output import ModelOutputError, parse_model_output
from aksara.generation.service import RagService
from aksara.generation.usage import RagOutcome
from aksara.interfaces.llm import LLMProvider, LLMRequest, LLMResponse
from aksara.interfaces.search import IndexedChunk, SearchProvider, SearchQuery
from tests.evaluation.support import (
    FIXED_REPORTED_AT,
    GOLDEN_DATASET_PATH,
    REPO_ROOT,
)
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.repository import MockDocumentRepository
from tests.integration.harness import (
    DEFAULT_TODAY,
    EvidenceQuotingLLMProvider,
    InMemoryLexicalSearchProvider,
)

PRODUCTION_REPORT_PATH = REPO_ROOT / "evaluation" / "reports" / "production-fixture-smoke-v1.json"
PRODUCTION_REPORTED_AT = FIXED_REPORTED_AT.replace(hour=12, minute=30)

PRODUCTION_SMOKE_CONFIG = RunConfiguration(
    run_id="production-fixture-smoke-v1",
    retrieval_profile="R2",
    prompt_version="rag-v1",
    code_revision="production-rag-test-doubles",
    embedding_model_id="fake-embedding-v1",
    reranking_model_id="none",
    generation_model_id="fixture-grounded-llm-v1",
    configuration_hash="production-fixture-smoke-config-v1",
    environment="test",
    evaluation_scope="production_fixture_smoke",
)


class RecordingSearchProvider:
    def __init__(self, inner: SearchProvider) -> None:
        self._inner = inner
        self._last_results: tuple[SearchResult, ...] = ()

    @property
    def last_results(self) -> tuple[SearchResult, ...]:
        return self._last_results

    def reset(self) -> None:
        self._last_results = ()

    async def index_chunks(self, chunks: Sequence[IndexedChunk]) -> None:
        await self._inner.index_chunks(chunks)

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        results = tuple(await self._inner.search(query))
        self._last_results = results
        return list(results)


class RecordingLLMProvider:
    def __init__(self, inner: LLMProvider) -> None:
        self._inner = inner
        self._last_response: LLMResponse | None = None
        self._call_count = 0

    @property
    def last_response(self) -> LLMResponse | None:
        return self._last_response

    @property
    def call_count(self) -> int:
        return self._call_count

    def reset(self) -> None:
        self._last_response = None
        self._call_count = 0

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self._call_count += 1
        response = await self._inner.generate(request)
        self._last_response = response
        return response


class ProductionRagSubject:
    def __init__(
        self,
        *,
        service: RagService,
        search: RecordingSearchProvider,
        llm: RecordingLLMProvider,
    ) -> None:
        self._service = service
        self._search = search
        self._llm = llm

    async def submit(self, request: SubjectRequest) -> Observation:
        self._search.reset()
        self._llm.reset()
        outcome = await self._service.answer_question(
            request.question,
            request.user_context,
            request_id=f"production-smoke-{request.query_id}",
        )
        retrieved = tuple(
            RetrievedCandidate(
                chunk_id=result.chunk.chunk_id,
                document_id=result.chunk.document_id,
                version_id=result.chunk.version_id,
                rank=result.rank,
                score=result.score,
            )
            for result in self._search.last_results
        )
        return Observation(
            query_id=request.query_id,
            answer=outcome.answer,
            retrieved=retrieved,
            claims=self._claims_for(outcome),
        )

    def _claims_for(self, outcome: RagOutcome) -> tuple[ClaimObservation, ...] | None:
        response = self._llm.last_response
        if response is None:
            return ()
        try:
            output = parse_model_output(response.text)
        except ModelOutputError:
            return None
        if output.disposition is AnswerDisposition.ABSTAINED:
            return ()
        if outcome.answer.disposition is not AnswerDisposition.ANSWERED:
            return None
        return tuple(
            ClaimObservation(
                claim=claim.claim,
                citation_ids=tuple(claim.citation_ids),
            )
            for claim in output.claims
        )


async def build_production_subject(
    dataset: GoldenDataset,
    *,
    llm: LLMProvider | None = None,
    config: RagConfig | None = None,
    today: date = DEFAULT_TODAY,
) -> ProductionRagSubject:
    repository = MockDocumentRepository()
    for document_id in sorted(dataset.documents):
        document = dataset.documents[document_id]
        latest = dataset.document_versions[document.latest_version_id]
        await repository.create_document(document, latest)
        older_versions = sorted(
            (
                version
                for version in dataset.document_versions.values()
                if version.document_id == document_id and version.version_id != latest.version_id
            ),
            key=lambda version: version.version,
        )
        for version in older_versions:
            await repository.create_version(version)

    search = InMemoryLexicalSearchProvider(today=today)
    embeddings = MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1")
    ordered_records = [
        dataset.chunk_records[chunk_id] for chunk_id in sorted(dataset.chunk_records)
    ]
    embedding_result = await embeddings.embed([record.chunk.text for record in ordered_records])
    indexed_chunks = [
        IndexedChunk(
            chunk=record.chunk,
            document_metadata=record.document_metadata,
            embedding=vector,
            embedding_model_id=embedding_result.model_id,
        )
        for record, vector in zip(
            ordered_records,
            embedding_result.vectors,
            strict=True,
        )
    ]
    await search.index_chunks(indexed_chunks)
    recording_search = RecordingSearchProvider(search)
    recording_llm = RecordingLLMProvider(llm if llm is not None else EvidenceQuotingLLMProvider())
    service = RagService(
        search_provider=recording_search,
        repository=repository,
        llm_provider=recording_llm,
        config=config
        or RagConfig(
            llm_retry_base_seconds=0.0,
            business_timezone="UTC",
        ),
        today_provider=lambda: today,
    )
    return ProductionRagSubject(
        service=service,
        search=recording_search,
        llm=recording_llm,
    )


async def run_production_smoke(
    *,
    llm: LLMProvider | None = None,
    config: RagConfig | None = None,
    recorded_at: datetime | None = PRODUCTION_REPORTED_AT,
) -> EvaluationReport:
    dataset = load_dataset(GOLDEN_DATASET_PATH)
    subject = await build_production_subject(dataset, llm=llm, config=config)
    return await run_evaluation(
        dataset,
        subject,
        config=PRODUCTION_SMOKE_CONFIG,
        recorded_at=recorded_at,
    )
