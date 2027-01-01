from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from aksara.evaluation.dataset import GoldenDataset, load_dataset
from aksara.evaluation.observations import (
    ClaimObservation,
    Observation,
    RetrievedCandidate,
    SubjectRequest,
)
from aksara.evaluation.runner import EvaluationReport, RunConfiguration, run_evaluation
from aksara.interfaces.llm import LLMProvider
from aksara.interfaces.search import IndexedChunk
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.repository import MockDocumentRepository
from tests.integration.harness import (
    DEFAULT_TODAY,
    EvidenceQuotingLLMProvider,
    InMemoryLexicalSearchProvider,
    answer_question,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DATASET_PATH = REPO_ROOT / "evaluation" / "datasets" / "aksara-golden-v1"
COMMITTED_SMOKE_REPORT_PATH = (
    REPO_ROOT / "evaluation" / "reports" / "contract-fixture-smoke-v1.json"
)
DEFAULT_THRESHOLDS_PATH = REPO_ROOT / "evaluation" / "thresholds" / "mvp-v1.json"
FIXED_REPORTED_AT = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)

CONTRACT_SMOKE_CONFIG = RunConfiguration(
    run_id="contract-fixture-smoke-v1",
    retrieval_profile="R2",
    prompt_version="rag-v1",
    code_revision="test-harness",
    embedding_model_id="fake-embedding-v1",
    reranking_model_id="none",
    generation_model_id="fixture-grounded-llm-v1",
    configuration_hash="contract-fixture-smoke-config-v1",
    environment="test",
    evaluation_scope="contract_fixture_smoke",
)


class DatasetContractSubject:
    def __init__(
        self,
        *,
        repository: MockDocumentRepository,
        search: InMemoryLexicalSearchProvider,
        llm: LLMProvider,
        today: date,
    ) -> None:
        self.repository = repository
        self.search = search
        self.llm = llm
        self.today = today

    async def submit(self, request: SubjectRequest) -> Observation:
        outcome = await answer_question(
            request.question,
            request.user_context,
            repository=self.repository,
            search=self.search,
            llm=self.llm,
            today=self.today,
        )
        retrieved = tuple(
            RetrievedCandidate(
                chunk_id=result.chunk.chunk_id,
                document_id=result.chunk.document_id,
                version_id=result.chunk.version_id,
                rank=result.rank,
                score=result.score,
            )
            for result in outcome.retrieved
        )
        claims = (
            tuple(
                ClaimObservation(claim=claim.claim, citation_ids=claim.citation_ids)
                for claim in outcome.claims
            )
            if outcome.claims is not None
            else None
        )
        return Observation(
            query_id=request.query_id,
            answer=outcome.answer,
            retrieved=retrieved,
            claims=claims,
        )


async def build_dataset_subject(
    dataset: GoldenDataset,
    *,
    llm: LLMProvider | None = None,
    today: date = DEFAULT_TODAY,
) -> DatasetContractSubject:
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
    llm_provider = llm if llm is not None else EvidenceQuotingLLMProvider()
    return DatasetContractSubject(
        repository=repository,
        search=search,
        llm=llm_provider,
        today=today,
    )


async def run_contract_smoke(
    *,
    llm: LLMProvider | None = None,
    recorded_at: datetime = FIXED_REPORTED_AT,
) -> EvaluationReport:
    dataset = load_dataset(GOLDEN_DATASET_PATH)
    subject = await build_dataset_subject(dataset, llm=llm)
    return await run_evaluation(
        dataset,
        subject,
        config=CONTRACT_SMOKE_CONFIG,
        recorded_at=recorded_at,
    )
