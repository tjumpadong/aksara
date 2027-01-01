"""Deterministic mock providers and stack builders for isolated benchmarks."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast

from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.search.documents.indexes.models import SearchIndex

from aksara.benchmark.dataset import BenchmarkDataset, BenchmarkDocument
from aksara.benchmark.errors import BenchmarkError
from aksara.domain.enums import DocumentStatus
from aksara.domain.errors import DocumentRepositoryError, DuplicateDocumentVersionError
from aksara.domain.models import (
    Document,
    DocumentVersion,
    UserContext,
    VersionFailure,
)
from aksara.generation.config import RagConfig
from aksara.generation.service import RagService
from aksara.ingestion.intake import build_stored_document, validate_submission
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionOutcome, IngestionPipeline, IngestionSettings
from aksara.interfaces.embeddings import EmbeddingResult
from aksara.interfaces.llm import FinishReason, LLMRequest, LLMResponse
from aksara.interfaces.repository import DocumentRepository
from aksara.providers.azure_search import AzureSearchProvider
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.diagnostics import DiagnosticsSink

FIXED_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
FIXED_TODAY = date(2026, 12, 16)
BENCH_EMBEDDING_MODEL_ID = "bench-mock-embedding-v1"
BENCH_EMBEDDING_DIMENSIONS = 3072
BENCH_CHAT_MODEL_ID = "bench-mock-chat-v1"
BENCH_USER_TOKEN = "bench-employee-token"  # noqa: S105 - synthetic benchmark bearer token
BENCH_USER_CONTEXT = UserContext(
    principal_id="bench-employee",
    roles=frozenset({"employee", "restricted_reader"}),
    department="operations",
)

_SEARCH_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "must",
        "of",
        "on",
        "or",
        "should",
        "that",
        "the",
        "this",
        "to",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "การ",
        "กับ",
        "ของ",
        "จาก",
        "จะ",
        "ได้",
        "ต้อง",
        "ที่",
        "ใน",
        "เป็น",
        "และ",
        "มี",
        "ไป",
        "เพื่อ",
        "ไม่",
        "ว่า",
    }
)
_SEARCH_MIN_SCORE = 0.25


def _search_tokens(text: str) -> frozenset[str]:
    return frozenset(token for token in text.split() if token and token not in _SEARCH_STOPWORDS)


class BenchmarkEmbeddingProvider:
    """Deterministic embedding double with negligible compute cost."""

    def __init__(
        self,
        *,
        dimensions: int = BENCH_EMBEDDING_DIMENSIONS,
        model_id: str = BENCH_EMBEDDING_MODEL_ID,
    ) -> None:
        if dimensions < 1:
            raise ValueError("dimensions must be positive")
        self._dimensions = dimensions
        self._model_id = model_id
        self.requests = 0
        self.texts_embedded = 0
        self.mock_compute_seconds = 0.0

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def model_id(self) -> str:
        return self._model_id

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        await asyncio.sleep(0)
        items = list(texts)
        compute_start = asyncio.get_running_loop().time()
        vectors: list[list[float]] = []
        for text in items:
            digest = hashlib.blake2b(text.encode("utf-8"), digest_size=32).digest()
            pattern = [((byte % 200) - 100) / 100.0 for byte in digest]
            repeats = (self._dimensions // len(pattern)) + 1
            vectors.append((pattern * repeats)[: self._dimensions])
        self.mock_compute_seconds += asyncio.get_running_loop().time() - compute_start
        self.requests += 1
        self.texts_embedded += len(items)
        return EmbeddingResult(
            vectors=vectors,
            model_id=self._model_id,
            dimensions=self._dimensions,
        )


class BenchmarkLLMProvider:
    """Deterministic grounded chat response without provider latency."""

    def __init__(self, *, model_id: str = BENCH_CHAT_MODEL_ID) -> None:
        self._model_id = model_id
        self.requests = 0
        self._response_text = json.dumps(
            {
                "disposition": "answered",
                "answer": "Grounded response based on the provided evidence [C1].",
                "claims": [
                    {
                        "claim": "Grounded response based on the provided evidence",
                        "citation_ids": ["C1"],
                    }
                ],
                "abstention_message": "",
            },
            ensure_ascii=False,
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        await asyncio.sleep(0)
        self.requests += 1
        input_tokens = sum(len(message.content.split()) for message in request.messages)
        output_tokens = max(1, len(self._response_text.split()))
        return LLMResponse(
            text=self._response_text,
            model_id=self._model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=FinishReason.STOP,
        )


class BenchmarkDocumentRepository:
    """In-memory document repository with pydantic copy semantics."""

    def __init__(self) -> None:
        self._documents: dict[str, Document] = {}
        self._versions: dict[str, DocumentVersion] = {}
        self._version_ids_by_document: dict[str, list[str]] = {}

    async def create_document(self, document: Document, version: DocumentVersion) -> None:
        await asyncio.sleep(0)
        if version.document_id != document.document_id:
            raise DocumentRepositoryError(
                f"version {version.version_id} does not belong to document {document.document_id}"
            )
        if (
            version.version_id != document.latest_version_id
            or version.version != document.latest_version
        ):
            raise DocumentRepositoryError(
                "initial version must match the document latest version pointer"
            )
        if document.document_id in self._documents or version.version_id in self._versions:
            raise DuplicateDocumentVersionError(
                f"document {document.document_id} or version {version.version_id} already exists"
            )
        self._documents[document.document_id] = document.model_copy(deep=True)
        self._versions[version.version_id] = version.model_copy(deep=True)
        self._version_ids_by_document[document.document_id] = [version.version_id]

    async def get_document(self, document_id: str) -> Document | None:
        await asyncio.sleep(0)
        document = self._documents.get(document_id)
        return None if document is None else document.model_copy(deep=True)

    async def create_version(self, version: DocumentVersion) -> None:
        await asyncio.sleep(0)
        parent = self._documents.get(version.document_id)
        if parent is None:
            raise DocumentRepositoryError(
                f"cannot create version for unknown document {version.document_id}"
            )
        existing_version = next(
            (
                candidate
                for candidate in self._versions.values()
                if candidate.document_id == version.document_id
                and candidate.version == version.version
            ),
            None,
        )
        if version.version_id in self._versions or existing_version is not None:
            raise DuplicateDocumentVersionError(
                f"version {version.version} already exists for document {version.document_id}"
            )
        self._versions[version.version_id] = version.model_copy(deep=True)
        self._version_ids_by_document.setdefault(version.document_id, []).append(version.version_id)
        if version.version >= parent.latest_version:
            payload = parent.model_dump()
            payload.update(
                {
                    "metadata": version.metadata,
                    "latest_version": version.version,
                    "latest_version_id": version.version_id,
                    "updated_at": version.created_at,
                }
            )
            self._documents[version.document_id] = Document.model_validate(payload)

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        await asyncio.sleep(0)
        version = self._versions.get(version_id)
        return None if version is None else version.model_copy(deep=True)

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        await asyncio.sleep(0)
        document = self._documents.get(document_id)
        if document is None:
            return None
        version = self._versions.get(document.latest_version_id)
        return None if version is None else version.model_copy(deep=True)

    async def update_version_status(
        self,
        version_id: str,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> None:
        await asyncio.sleep(0)
        existing = self._versions.get(version_id)
        if existing is None:
            raise DocumentRepositoryError(f"unknown version {version_id}")
        payload = existing.model_dump()
        payload.update(
            {
                "status": status,
                "indexed_at": indexed_at,
                "failure": failure,
            }
        )
        self._versions[version_id] = DocumentVersion.model_validate(payload)


class MockIndexingResult:
    """Search upload result shaped like the Azure SDK response."""

    def __init__(self, *, key: str, succeeded: bool = True, status_code: int = 200) -> None:
        self.key = key
        self.succeeded = succeeded
        self.status_code = status_code


class MockSearchHit(dict[str, object]):
    """Search hit mapping with SDK-compatible score attributes."""

    def __init__(
        self,
        document: dict[str, object],
        *,
        score: float,
        reranker_score: float,
    ) -> None:
        super().__init__(document)
        self.score = score
        self.reranker_score = reranker_score


class MockPagedResults:
    """Async iterator matching the Azure Search result paging surface."""

    def __init__(self, hits: Sequence[MockSearchHit]) -> None:
        self._hits = list(hits)
        self._index = 0

    def __aiter__(self) -> MockPagedResults:
        return self

    async def __anext__(self) -> MockSearchHit:
        if self._index >= len(self._hits):
            raise StopAsyncIteration
        hit = self._hits[self._index]
        self._index += 1
        return hit


class MockSearchClient:
    """Async Azure Search client double with deterministic lexical scoring."""

    def __init__(self, *, retain_documents: bool = True) -> None:
        self._retain_documents = retain_documents
        self.uploaded_documents: dict[str, dict[str, object]] = {}
        self._document_tokens: dict[str, frozenset[str]] = {}
        self.search_call_count = 0
        self.upload_call_count = 0
        self.uploaded_document_count = 0

    async def upload_documents(
        self,
        documents: Sequence[dict[str, object]],
    ) -> list[MockIndexingResult]:
        await asyncio.sleep(0)
        batch = list(documents)
        self.upload_call_count += 1
        self.uploaded_document_count += len(batch)
        results: list[MockIndexingResult] = []
        for document in batch:
            chunk_id = str(document["chunk_id"])
            if self._retain_documents:
                stored = dict(document)
                self.uploaded_documents[chunk_id] = stored
                self._document_tokens[chunk_id] = _search_tokens(
                    str(stored.get("lexical_text", ""))
                )
            results.append(MockIndexingResult(key=chunk_id))
        return results

    async def search(self, **kwargs: Any) -> MockPagedResults:
        await asyncio.sleep(0)
        self.search_call_count += 1
        if not self._retain_documents:
            return MockPagedResults([])
        query_tokens = _search_tokens(str(kwargs.get("search_text", "")))
        if not query_tokens:
            return MockPagedResults([])
        scored: list[tuple[float, str, dict[str, object]]] = []
        for chunk_id, document in self.uploaded_documents.items():
            document_tokens = self._document_tokens.get(chunk_id, frozenset())
            matched = len(query_tokens & document_tokens)
            if matched == 0:
                continue
            ratio = matched / len(query_tokens)
            if ratio < _SEARCH_MIN_SCORE:
                continue
            scored.append((ratio, chunk_id, document))
        scored.sort(key=lambda entry: (-entry[0], entry[1]))
        top = int(kwargs.get("top", 50))
        select = kwargs.get("select")
        fields = [str(field) for field in select] if isinstance(select, list | tuple) else None
        hits: list[MockSearchHit] = []
        for ratio, _, document in scored[:top]:
            payload: dict[str, object] = {}
            for field_name in fields or list(document):
                if field_name in document:
                    payload[field_name] = document[field_name]
            provider_score = round(0.05 + 0.9 * ratio, 6)
            reranker_score = min(4.0, round(2.0 + 2.0 * ratio, 6))
            hits.append(
                MockSearchHit(
                    payload,
                    score=provider_score,
                    reranker_score=reranker_score,
                )
            )
        return MockPagedResults(hits)


class MockIndexClient:
    """Async Azure Search index management double."""

    def __init__(self) -> None:
        self.index: SearchIndex | None = None
        self.created_indices: list[SearchIndex] = []
        self.get_index_call_count = 0

    async def get_index(self, name: str) -> SearchIndex:
        await asyncio.sleep(0)
        self.get_index_call_count += 1
        if self.index is None:
            raise ResourceNotFoundError(f"index {name} not found")
        return self.index

    async def create_or_update_index(self, index: SearchIndex) -> SearchIndex:
        await asyncio.sleep(0)
        self.created_indices.append(index)
        self.index = index
        return index


def build_retrieval_config(embedding_dimensions: int) -> RetrievalConfig:
    """Return retrieval configuration aligned with the MVP defaults."""

    return RetrievalConfig(
        business_timezone="UTC",
        thai_tokenizer_engine="newmm",
        embedding_dimensions=embedding_dimensions,
        search_candidate_limit=50,
        search_rerank_min_score=2.0,
        retrieval_result_limit=20,
        search_timeout_seconds=5.0,
        search_max_retries=1,
        embedding_timeout_seconds=10.0,
        embedding_max_retries=2,
        index_name="aksara-chunks",
    )


def build_rag_config() -> RagConfig:
    """Return RAG orchestration configuration aligned with the MVP defaults."""

    return RagConfig(
        business_timezone="UTC",
        fallback_model_id="bench-mock/chat",
    )


def build_ingestion_settings(embedding_dimensions: int) -> IngestionSettings:
    """Return ingestion settings aligned with the MVP defaults."""

    return IngestionSettings(
        pipeline_version="mvp-1",
        chunk_max_tokens=500,
        chunk_overlap_tokens=0,
        embedding_model_id=BENCH_EMBEDDING_MODEL_ID,
        embedding_dimensions=embedding_dimensions,
        embedding_batch_size=32,
        business_timezone="UTC",
    )


@dataclass(frozen=True, slots=True)
class BenchmarkStack:
    """Deterministic production-module stack with mock provider boundaries."""

    repository: BenchmarkDocumentRepository
    embedding: BenchmarkEmbeddingProvider
    search_client: MockSearchClient
    index_client: MockIndexClient
    search: AzureSearchProvider
    retrieval_config: RetrievalConfig
    rag_config: RagConfig
    llm: BenchmarkLLMProvider
    rag_service: RagService
    seed_chunks: int
    seed_documents: int
    seed_duration_seconds: float


def build_search_provider(
    stack: BenchmarkStack,
    *,
    diagnostics_sink: DiagnosticsSink | None = None,
) -> AzureSearchProvider:
    """Construct a search adapter over the stack's mock SDK clients."""

    return AzureSearchProvider(
        embedding_provider=stack.embedding,
        search_client=cast(SearchClient, stack.search_client),
        index_client=cast(SearchIndexClient, stack.index_client),
        config=stack.retrieval_config,
        diagnostics_sink=diagnostics_sink,
        clock=lambda: FIXED_NOW,
    )


def build_ingestion_pipeline(
    stack: BenchmarkStack,
    *,
    embedding_dimensions: int,
) -> IngestionPipeline:
    """Construct the production ingestion pipeline using the stack's mocks."""

    return IngestionPipeline(
        parser=PlainTextDocumentParser(),
        embedding_provider=stack.embedding,
        repository=stack.repository,
        search_provider=stack.search,
        settings=build_ingestion_settings(embedding_dimensions),
        clock=lambda: FIXED_NOW,
    )


async def create_stack(
    dataset: BenchmarkDataset,
    *,
    embedding_dimensions: int = BENCH_EMBEDDING_DIMENSIONS,
    retain_index_documents: bool = True,
    seed: bool = True,
    diagnostics_sink: DiagnosticsSink | None = None,
) -> BenchmarkStack:
    """Build and optionally seed the deterministic benchmark stack."""

    repository = BenchmarkDocumentRepository()
    embedding = BenchmarkEmbeddingProvider(dimensions=embedding_dimensions)
    search_client = MockSearchClient(retain_documents=retain_index_documents)
    index_client = MockIndexClient()
    retrieval_config = build_retrieval_config(embedding_dimensions)
    provider = AzureSearchProvider(
        embedding_provider=embedding,
        search_client=cast(SearchClient, search_client),
        index_client=cast(SearchIndexClient, index_client),
        config=retrieval_config,
        diagnostics_sink=diagnostics_sink,
        clock=lambda: FIXED_NOW,
    )
    await provider.ensure_index(embedding_model_id=BENCH_EMBEDDING_MODEL_ID)
    llm = BenchmarkLLMProvider()
    rag_config = build_rag_config()
    rag_service = RagService(
        search_provider=provider,
        repository=repository,
        llm_provider=llm,
        config=rag_config,
        today_provider=lambda: FIXED_TODAY,
    )
    stack = BenchmarkStack(
        repository=repository,
        embedding=embedding,
        search_client=search_client,
        index_client=index_client,
        search=provider,
        retrieval_config=retrieval_config,
        rag_config=rag_config,
        llm=llm,
        rag_service=rag_service,
        seed_chunks=0,
        seed_documents=0,
        seed_duration_seconds=0.0,
    )
    if not seed:
        return stack

    pipeline = build_ingestion_pipeline(stack, embedding_dimensions=embedding_dimensions)
    started = asyncio.get_running_loop().time()
    chunks_total = 0
    for document in dataset.documents:
        outcome = await ingest_dataset_document(
            pipeline=pipeline,
            repository=repository,
            document=document,
            version_id=f"{document.document_id}-v1",
        )
        chunks_total += outcome.chunks_indexed
    seed_duration = asyncio.get_running_loop().time() - started
    return BenchmarkStack(
        repository=repository,
        embedding=embedding,
        search_client=search_client,
        index_client=index_client,
        search=provider,
        retrieval_config=retrieval_config,
        rag_config=rag_config,
        llm=llm,
        rag_service=rag_service,
        seed_chunks=chunks_total,
        seed_documents=len(dataset.documents),
        seed_duration_seconds=round(seed_duration, 6),
    )


async def prepare_stored_version(
    repository: DocumentRepository,
    document: BenchmarkDocument,
    version_id: str,
) -> DocumentVersion:
    """Validate and persist one stored document version without ingesting it."""

    upload = validate_submission(
        metadata=document.metadata,
        filename=document.filename,
        media_type=document.media_type,
        content=document.content,
    )
    stored_document, version = build_stored_document(
        upload,
        document_id=document.document_id,
        version_id=version_id,
        created_at=FIXED_NOW,
    )
    await repository.create_document(stored_document, version)
    return version


async def ingest_dataset_document(
    *,
    pipeline: IngestionPipeline,
    repository: BenchmarkDocumentRepository,
    document: BenchmarkDocument,
    version_id: str,
) -> IngestionOutcome:
    """Store and process one dataset document through the production pipeline."""

    version = await prepare_stored_version(repository, document, version_id)
    outcome = await pipeline.process(version.version_id, document.content)
    if outcome.status is not DocumentStatus.ACTIVE:
        raise BenchmarkError(
            f"dataset document {document.document_id!r} ended in {outcome.status.value}"
        )
    return outcome
