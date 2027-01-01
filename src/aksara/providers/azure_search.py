"""Azure AI Search adapter implementing the shared SearchProvider contract."""

import asyncio
import json
import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from azure.core.credentials import AzureKeyCredential
from azure.core.credentials_async import AsyncTokenCredential
from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    HnswParameters,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    VectorSearch,
    VectorSearchProfile,
)
from azure.search.documents.models import VectorizedQuery
from opentelemetry import trace

from aksara.config import Settings
from aksara.domain.errors import EmbeddingProviderError, SearchProviderError
from aksara.domain.models import SearchResult
from aksara.ingestion.errors import EmbeddingModelMismatchError
from aksara.interfaces.embeddings import EmbeddingProvider, EmbeddingResult
from aksara.interfaces.search import IndexedChunk, SearchQuery
from aksara.middleware import request_id_context
from aksara.observability.fields import error_code_for
from aksara.observability.metrics import record_embedding, record_retry
from aksara.retrieval.authorization import AuthorizationPolicy, is_effective
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.diagnostics import (
    DENSE_UNAVAILABLE,
    RERANKER_UNAVAILABLE,
    DiagnosticScore,
    DiagnosticsSink,
    SearchDiagnostics,
    emit_diagnostics,
)
from aksara.retrieval.errors import (
    AuthorizationDeniedError,
    AuthorizationPolicyError,
    IndexRecordMappingError,
    RetrievalConfigurationError,
)
from aksara.retrieval.filters import CompiledSearchFilter, SearchFilterCompiler, business_date_for
from aksara.retrieval.mapping import (
    INDEX_DOCUMENT_FIELDS,
    RESULT_SELECT_FIELDS,
    SearchIndexRecord,
    map_index_record,
    map_indexed_chunk,
)
from aksara.retrieval.normalization import LexicalAnalysis, ThaiLexicalProcessor
from aksara.retrieval.ranking import RankingCandidate, rank_candidates

INDEX_IDENTITY_PREFIX = "aksara-index-identity:"
INDEX_SCHEMA_VERSION = "1"
VECTOR_FIELD_NAME = "content_vector"
VECTOR_PROFILE_NAME = "aksara-hnsw-profile"
VECTOR_ALGORITHM_NAME = "aksara-hnsw"
LEXICAL_FIELD_NAME = "lexical_text"
LEXICAL_ANALYZER_NAME = "standard.lucene"
INDEX_UPLOAD_BATCH_SIZE = 100
_RETRY_BASE_SECONDS = 0.05
_RETRY_MAX_SECONDS = 0.5
_LOGGER = logging.getLogger("aksara.retrieval")
_TRACER = trace.get_tracer("aksara.retrieval")


@dataclass(frozen=True)
class IndexIdentity:
    """Index-level identity that must match query and chunk configuration."""

    embedding_model_id: str
    embedding_dimensions: int
    tokenizer_config_version: str
    schema_version: str = INDEX_SCHEMA_VERSION

    def to_description(self) -> str:
        payload = {
            "embedding_model_id": self.embedding_model_id,
            "embedding_dimensions": self.embedding_dimensions,
            "tokenizer_config_version": self.tokenizer_config_version,
            "schema_version": self.schema_version,
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return f"{INDEX_IDENTITY_PREFIX}{serialized}"

    @classmethod
    def from_description(cls, description: str | None) -> "IndexIdentity":
        if not description or INDEX_IDENTITY_PREFIX not in description:
            raise RetrievalConfigurationError("search index identity metadata is missing")
        serialized = description.split(INDEX_IDENTITY_PREFIX, 1)[1].strip()
        try:
            payload = json.loads(serialized)
        except json.JSONDecodeError as exc:
            raise RetrievalConfigurationError("search index identity metadata is invalid") from exc
        if not isinstance(payload, dict):
            raise RetrievalConfigurationError("search index identity metadata is invalid")
        model_id = payload.get("embedding_model_id")
        dimensions = payload.get("embedding_dimensions")
        tokenizer_version = payload.get("tokenizer_config_version")
        schema_version = payload.get("schema_version")
        if (
            not isinstance(model_id, str)
            or not model_id.strip()
            or not isinstance(dimensions, int)
            or isinstance(dimensions, bool)
            or dimensions < 1
            or not isinstance(tokenizer_version, str)
            or not tokenizer_version.strip()
            or schema_version != INDEX_SCHEMA_VERSION
        ):
            raise RetrievalConfigurationError("search index identity metadata is invalid")
        return cls(
            embedding_model_id=model_id,
            embedding_dimensions=dimensions,
            tokenizer_config_version=tokenizer_version,
            schema_version=INDEX_SCHEMA_VERSION,
        )


def build_index_schema(*, config: RetrievalConfig, identity: IndexIdentity) -> SearchIndex:
    """Build the Azure AI Search index schema for the MVP retrieval design."""
    if identity.embedding_dimensions != config.embedding_dimensions:
        raise RetrievalConfigurationError(
            "index embedding dimensions do not match configured dimensions"
        )
    fields = [
        SearchField(
            name="chunk_id",
            type=SearchFieldDataType.String,
            key=True,
            filterable=True,
            retrievable=True,
        ),
        SearchField(
            name="document_id",
            type=SearchFieldDataType.String,
            filterable=True,
            retrievable=True,
        ),
        SearchField(
            name="version_id",
            type=SearchFieldDataType.String,
            filterable=True,
            retrievable=True,
        ),
        SearchField(
            name="version",
            type=SearchFieldDataType.Int32,
            filterable=True,
            retrievable=True,
        ),
        SearchField(name="ordinal", type=SearchFieldDataType.Int32, retrievable=True),
        SearchField(
            name="title",
            type=SearchFieldDataType.String,
            searchable=True,
            retrievable=True,
        ),
        SearchField(name="owner", type=SearchFieldDataType.String, retrievable=True),
        SearchField(
            name="department",
            type=SearchFieldDataType.String,
            filterable=True,
            retrievable=True,
        ),
        SearchField(
            name="classification",
            type=SearchFieldDataType.String,
            filterable=True,
            retrievable=True,
        ),
        SearchField(name="language", type=SearchFieldDataType.String, retrievable=True),
        SearchField(name="chunk_language", type=SearchFieldDataType.String, retrievable=True),
        SearchField(
            name="effective_from",
            type=SearchFieldDataType.DateTimeOffset,
            filterable=True,
            retrievable=True,
        ),
        SearchField(
            name="effective_to",
            type=SearchFieldDataType.DateTimeOffset,
            filterable=True,
            retrievable=True,
        ),
        SearchField(name="source_reference", type=SearchFieldDataType.String, retrievable=True),
        SearchField(
            name="section_path",
            type=SearchFieldDataType.Collection(SearchFieldDataType.String),
            retrievable=True,
        ),
        SearchField(name="page", type=SearchFieldDataType.Int32, retrievable=True),
        SearchField(name="start_offset", type=SearchFieldDataType.Int32, retrievable=True),
        SearchField(name="end_offset", type=SearchFieldDataType.Int32, retrievable=True),
        SearchField(name="token_count", type=SearchFieldDataType.Int32, retrievable=True),
        SearchField(
            name="pipeline_version",
            type=SearchFieldDataType.String,
            filterable=True,
            retrievable=True,
        ),
        SearchField(
            name="text",
            type=SearchFieldDataType.String,
            searchable=True,
            retrievable=True,
        ),
        SearchField(
            name=LEXICAL_FIELD_NAME,
            type=SearchFieldDataType.String,
            searchable=True,
            analyzer_name=LEXICAL_ANALYZER_NAME,
            retrievable=False,
        ),
        SearchField(
            name=VECTOR_FIELD_NAME,
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            retrievable=False,
            vector_search_dimensions=identity.embedding_dimensions,
            vector_search_profile_name=VECTOR_PROFILE_NAME,
        ),
        SearchField(
            name="embedding_model_id",
            type=SearchFieldDataType.String,
            filterable=True,
            retrievable=True,
        ),
        SearchField(
            name="tokenizer_config_version",
            type=SearchFieldDataType.String,
            filterable=True,
            retrievable=True,
        ),
    ]
    vector_search = VectorSearch(
        algorithms=[
            HnswAlgorithmConfiguration(
                name=VECTOR_ALGORITHM_NAME,
                parameters=HnswParameters(metric="cosine"),
            )
        ],
        profiles=[
            VectorSearchProfile(
                name=VECTOR_PROFILE_NAME,
                algorithm_configuration_name=VECTOR_ALGORITHM_NAME,
            )
        ],
    )
    semantic_search = SemanticSearch(
        default_configuration_name=config.semantic_configuration_name,
        configurations=[
            SemanticConfiguration(
                name=config.semantic_configuration_name,
                prioritized_fields=SemanticPrioritizedFields(
                    title_field=SemanticField(field_name="title"),
                    content_fields=[SemanticField(field_name="text")],
                ),
            )
        ],
    )
    return SearchIndex(
        name=config.index_name,
        description=identity.to_description(),
        fields=fields,
        vector_search=vector_search,
        semantic_search=semantic_search,
    )


@dataclass(frozen=True)
class _RawHit:
    document: Mapping[str, object]
    score: float | None
    reranker_score: float | None


class AzureSearchProvider:
    """Azure AI Search hybrid retrieval adapter behind SearchProvider."""

    def __init__(
        self,
        *,
        embedding_provider: EmbeddingProvider,
        search_client: SearchClient,
        index_client: SearchIndexClient,
        config: RetrievalConfig,
        policy: AuthorizationPolicy | None = None,
        lexical_processor: ThaiLexicalProcessor | None = None,
        diagnostics_sink: DiagnosticsSink | None = None,
        clock: Callable[[], datetime] | None = None,
        close_clients: bool = False,
    ) -> None:
        self._embedding_provider = embedding_provider
        self._search_client = search_client
        self._index_client = index_client
        self._config = config
        self._policy = policy if policy is not None else AuthorizationPolicy()
        self._lexical_processor = (
            lexical_processor
            if lexical_processor is not None
            else ThaiLexicalProcessor(engine=config.thai_tokenizer_engine)
        )
        self._filter_compiler = SearchFilterCompiler(
            policy=self._policy,
            timezone=config.timezone,
        )
        self._diagnostics_sink = diagnostics_sink
        self._clock = clock
        self._close_clients = close_clients

    @classmethod
    def from_settings(
        cls,
        *,
        settings: Settings,
        embedding_provider: EmbeddingProvider,
        credential: AsyncTokenCredential | AzureKeyCredential | None = None,
        policy: AuthorizationPolicy | None = None,
        diagnostics_sink: DiagnosticsSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> "AzureSearchProvider":
        """Create an adapter from application settings and an embedding provider."""
        if settings.azure_search_endpoint is None:
            raise ValueError("AZURE_SEARCH_ENDPOINT must be set for Azure AI Search retrieval")
        if not settings.azure_search_index_name.strip():
            raise ValueError("AZURE_SEARCH_INDEX_NAME must not be empty")
        resolved_credential: AsyncTokenCredential | AzureKeyCredential
        if credential is not None:
            resolved_credential = credential
        else:
            from azure.identity.aio import DefaultAzureCredential

            resolved_credential = DefaultAzureCredential()
        endpoint = str(settings.azure_search_endpoint)
        config = RetrievalConfig.from_settings(settings)
        index_client = SearchIndexClient(endpoint=endpoint, credential=resolved_credential)
        search_client = SearchClient(
            endpoint=endpoint,
            index_name=settings.azure_search_index_name,
            credential=resolved_credential,
        )
        return cls(
            embedding_provider=embedding_provider,
            search_client=search_client,
            index_client=index_client,
            config=config,
            policy=policy,
            diagnostics_sink=diagnostics_sink,
            clock=clock,
            close_clients=True,
        )

    async def close(self) -> None:
        """Close owned SDK clients when the adapter was built from settings."""
        if not self._close_clients:
            return
        for client in (self._search_client, self._index_client):
            close = getattr(client, "close", None)
            if callable(close):
                result = close()
                if asyncio.iscoroutine(result):
                    await result

    async def ensure_index(self, *, embedding_model_id: str) -> None:
        """Create or update the index schema and identity metadata."""
        if not embedding_model_id.strip():
            raise SearchProviderError("embedding model identifier must not be empty")
        identity = IndexIdentity(
            embedding_model_id=embedding_model_id,
            embedding_dimensions=self._config.embedding_dimensions,
            tokenizer_config_version=self._lexical_processor.tokenizer_config_version,
        )
        try:
            schema = build_index_schema(config=self._config, identity=identity)
        except RetrievalConfigurationError as exc:
            raise SearchProviderError(str(exc)) from exc
        try:
            await self._index_client.create_or_update_index(schema)
        except Exception as exc:
            raise _to_search_error(exc) from exc

    async def index_chunks(self, chunks: Sequence[IndexedChunk]) -> None:
        """Idempotently upsert chunk records with derived lexical and vector fields."""
        if not chunks:
            return
        identity = await self._load_and_verify_index_identity()
        model_ids = {item.embedding_model_id for item in chunks}
        if len(model_ids) != 1:
            raise SearchProviderError(
                "index configuration mismatch: chunk embeddings use multiple model identifiers"
            )
        model_id = next(iter(model_ids))
        if model_id != identity.embedding_model_id:
            raise SearchProviderError(
                "index configuration mismatch: chunk embedding model differs from index identity"
            )
        if self._lexical_processor.tokenizer_config_version != identity.tokenizer_config_version:
            raise SearchProviderError(
                "index configuration mismatch: tokenizer configuration differs from index identity"
            )
        documents: list[dict[str, object]] = []
        for item in chunks:
            if len(item.embedding) != identity.embedding_dimensions:
                raise SearchProviderError(
                    "index configuration mismatch: chunk embedding dimensions differ from index"
                )
            try:
                documents.append(map_indexed_chunk(item, lexical_processor=self._lexical_processor))
            except IndexRecordMappingError as exc:
                raise SearchProviderError("index record mapping failed") from exc

        for start in range(0, len(documents), INDEX_UPLOAD_BATCH_SIZE):
            batch = documents[start : start + INDEX_UPLOAD_BATCH_SIZE]
            try:
                results = await self._search_client.upload_documents(documents=batch)
            except Exception as exc:
                raise _to_search_error(exc) from exc
            for result in results:
                if not getattr(result, "succeeded", False):
                    raise SearchProviderError("search indexing failed")

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        """Run an authorized hybrid search and return ranked contract results."""
        stage_timings: dict[str, float] = {}
        degraded: set[str] = set()
        now = self._clock() if self._clock is not None else datetime.now(self._config.timezone)
        try:
            compiled_filter = self._filter_compiler.compile_now(query.user_context, now=now)
        except AuthorizationDeniedError:
            emit_diagnostics(
                self._diagnostics_sink,
                SearchDiagnostics(
                    outcome="denied",
                    policy_version=self._policy.policy_version,
                    filter_hash="",
                    business_date=business_date_for(self._config.timezone, now),
                    candidate_limit=self._config.search_candidate_limit,
                    returned_count=0,
                    error_code="authorization_denied",
                    request_id=request_id_context.get(),
                ),
            )
            return []
        except AuthorizationPolicyError as exc:
            raise SearchProviderError("authorization filter compilation failed") from exc

        analyze_start = time.perf_counter()
        analysis = self._lexical_processor.analyze(query.query)
        stage_timings["normalize"] = _elapsed_ms(analyze_start)
        if not analysis.normalized_text:
            emit_diagnostics(
                self._diagnostics_sink,
                SearchDiagnostics(
                    outcome="empty",
                    policy_version=compiled_filter.policy_version,
                    filter_hash=compiled_filter.filter_hash,
                    business_date=compiled_filter.business_date,
                    candidate_limit=self._config.search_candidate_limit,
                    returned_count=0,
                    stage_timings_ms=stage_timings,
                    request_id=request_id_context.get(),
                ),
            )
            return []

        identity_start = time.perf_counter()
        identity = await self._load_and_verify_index_identity()
        if identity.tokenizer_config_version != self._lexical_processor.tokenizer_config_version:
            raise SearchProviderError(
                "index configuration mismatch: tokenizer configuration differs from index identity"
            )
        stage_timings["index_identity"] = _elapsed_ms(identity_start)

        embed_start = time.perf_counter()
        with _TRACER.start_as_current_span(
            "retrieval.embedding", record_exception=False, set_status_on_exception=False
        ) as embed_span:
            query_vector, embedding_failed = await self._embed_query(analysis, identity)
            embed_duration_ms = _elapsed_ms(embed_start)
            embed_outcome = "degraded" if embedding_failed else "success"
            embed_span.set_attribute("embedding.model_id", identity.embedding_model_id)
            embed_span.set_attribute("embedding.outcome", embed_outcome)
        stage_timings["embedding"] = embed_duration_ms
        record_embedding(
            duration_ms=embed_duration_ms,
            model_id=identity.embedding_model_id,
            outcome=embed_outcome,
        )
        if embedding_failed:
            degraded.add(DENSE_UNAVAILABLE)
            _LOGGER.warning(
                "retrieval.embedding.degraded",
                extra={
                    "event": "retrieval.embedding.degraded",
                    "outcome": "degraded",
                    "stage": "embedding",
                    "reason_code": DENSE_UNAVAILABLE,
                    "model_id": identity.embedding_model_id,
                    "duration_ms": embed_duration_ms,
                },
            )
        else:
            _LOGGER.info(
                "retrieval.embedding.completed",
                extra={
                    "event": "retrieval.embedding.completed",
                    "outcome": "success",
                    "stage": "embedding",
                    "model_id": identity.embedding_model_id,
                    "duration_ms": embed_duration_ms,
                },
            )

        search_start = time.perf_counter()
        with _TRACER.start_as_current_span(
            "retrieval.search", record_exception=False, set_status_on_exception=False
        ) as search_span:
            hits, dense_enabled, reranker_failed = await self._execute_search(
                analysis=analysis,
                compiled_filter=compiled_filter,
                query_vector=query_vector,
            )
            search_duration_ms = _elapsed_ms(search_start)
            search_span.set_attribute("retrieval.dense_enabled", dense_enabled)
            search_span.set_attribute("retrieval.reranker_failed", reranker_failed)
            search_span.set_attribute("retrieval.candidate_count", len(hits))
        if not dense_enabled:
            degraded.add(DENSE_UNAVAILABLE)
        if reranker_failed:
            degraded.add(RERANKER_UNAVAILABLE)
        stage_timings["search"] = search_duration_ms

        rank_start = time.perf_counter()
        candidates: list[RankingCandidate] = []
        for raw_hit in hits[: self._config.search_candidate_limit]:
            try:
                record = map_index_record(raw_hit.document)
            except IndexRecordMappingError:
                continue
            _verify_record_identity(record, identity)
            if not self._policy.can_read_metadata(
                record.document_metadata,
                query.user_context,
            ):
                continue
            if not is_effective(record.document_metadata, compiled_filter.business_date):
                continue
            if raw_hit.score is None:
                continue
            candidates.append(
                RankingCandidate(
                    chunk=record.chunk,
                    document_metadata=record.document_metadata,
                    provider_score=raw_hit.score,
                    reranker_score=raw_hit.reranker_score,
                )
            )
        ranking = rank_candidates(
            candidates,
            limit=query.limit,
            min_rerank_score=self._config.search_rerank_min_score,
            semantic_requested=True,
            reranker_failed=reranker_failed,
        )
        degraded.update(ranking.degraded_flags)
        stage_timings["ranking"] = _elapsed_ms(rank_start)
        results = list(ranking.results)
        outcome = "degraded" if degraded else ("ok" if results else "empty")
        log_extra: dict[str, str | int | float | bool | None] = {
            "event": "retrieval.search.completed",
            "outcome": outcome,
            "stage": "search",
            "candidate_count": len(hits),
            "result_count": len(results),
            "duration_ms": search_duration_ms,
            "degraded": bool(degraded),
        }
        if degraded:
            log_extra["reason_code"] = ",".join(sorted(degraded))
            _LOGGER.warning("retrieval.search.completed", extra=log_extra)
        else:
            _LOGGER.info("retrieval.search.completed", extra=log_extra)
        emit_diagnostics(
            self._diagnostics_sink,
            SearchDiagnostics(
                outcome=outcome,
                policy_version=compiled_filter.policy_version,
                filter_hash=compiled_filter.filter_hash,
                business_date=compiled_filter.business_date,
                candidate_limit=self._config.search_candidate_limit,
                returned_count=len(results),
                degraded_flags=tuple(sorted(degraded)),
                stage_timings_ms=stage_timings,
                request_id=request_id_context.get(),
                candidate_count=len(hits),
                eligible_count=len(candidates),
                scores=tuple(
                    DiagnosticScore(
                        chunk_id=result.chunk.chunk_id,
                        score=result.score,
                        rank=result.rank,
                    )
                    for result in results
                ),
            ),
        )
        return results

    async def _embed_query(
        self,
        analysis: LexicalAnalysis,
        identity: IndexIdentity,
    ) -> tuple[list[float] | None, bool]:
        result: EmbeddingResult | None = None
        attempts = self._config.embedding_max_retries + 1
        for attempt in range(attempts):
            try:
                result = await asyncio.wait_for(
                    self._embedding_provider.embed([analysis.normalized_text]),
                    timeout=self._config.embedding_timeout_seconds,
                )
                break
            except EmbeddingModelMismatchError as exc:
                raise SearchProviderError(
                    "index configuration mismatch: query embedding model or dimensions "
                    "differ from index identity"
                ) from exc
            except Exception as exc:
                code = error_code_for(exc)
                if not _is_embedding_transient(exc) or attempt + 1 >= attempts:
                    _LOGGER.warning(
                        "retrieval.embedding.failed",
                        extra={
                            "event": "retrieval.embedding.failed",
                            "outcome": "degraded",
                            "stage": "embedding",
                            "error_code": code,
                            "error_type": type(exc).__name__,
                            "attempt": attempt + 1,
                            "model_id": identity.embedding_model_id,
                        },
                    )
                    return None, True
                _LOGGER.warning(
                    "retrieval.embedding.retry",
                    extra={
                        "event": "retrieval.embedding.retry",
                        "outcome": "retrying",
                        "stage": "embedding",
                        "error_code": code,
                        "error_type": type(exc).__name__,
                        "attempt": attempt + 1,
                        "model_id": identity.embedding_model_id,
                    },
                )
                record_retry(stage="retrieval", error_code=code)
                await asyncio.sleep(min(_RETRY_BASE_SECONDS * (2**attempt), _RETRY_MAX_SECONDS))
        if result is None:
            return None, True

        if result.dimensions != identity.embedding_dimensions:
            raise SearchProviderError(
                "index configuration mismatch: query embedding dimensions differ from index"
            )
        if result.model_id != identity.embedding_model_id:
            raise SearchProviderError(
                "index configuration mismatch: query embedding model differs from index identity"
            )
        if len(result.vectors) != 1:
            return None, True
        vector = result.vectors[0]
        if len(vector) != identity.embedding_dimensions:
            raise SearchProviderError(
                "index configuration mismatch: query embedding dimensions differ from index"
            )
        if not all(math.isfinite(value) for value in vector):
            return None, True
        return list(vector), False

    async def _execute_search(
        self,
        *,
        analysis: LexicalAnalysis,
        compiled_filter: CompiledSearchFilter,
        query_vector: list[float] | None,
    ) -> tuple[list[_RawHit], bool, bool]:
        dense_enabled = query_vector is not None
        reranker_failed = False

        def build_kwargs(*, use_vector: bool, use_semantic: bool) -> dict[str, Any]:
            return self._build_query_kwargs(
                analysis=analysis,
                compiled_filter=compiled_filter,
                query_vector=query_vector if use_vector else None,
                use_semantic=use_semantic,
            )

        try:
            hits = await self._execute_with_retries(
                build_kwargs(use_vector=dense_enabled, use_semantic=True)
            )
            return hits, dense_enabled, reranker_failed
        except Exception as first_error:
            if _is_semantic_failure(first_error):
                reranker_failed = True
                try:
                    hits = await self._execute_with_retries(
                        build_kwargs(use_vector=dense_enabled, use_semantic=False)
                    )
                    return hits, dense_enabled, reranker_failed
                except Exception as second_error:
                    if dense_enabled and _is_vector_rejection(second_error):
                        dense_enabled = False
                        try:
                            hits = await self._execute_with_retries(
                                build_kwargs(use_vector=False, use_semantic=False)
                            )
                            return hits, dense_enabled, reranker_failed
                        except Exception as third_error:
                            raise _to_search_error(third_error) from third_error
                    raise _to_search_error(second_error) from second_error
            if dense_enabled and _is_vector_rejection(first_error):
                dense_enabled = False
                try:
                    hits = await self._execute_with_retries(
                        build_kwargs(use_vector=False, use_semantic=True)
                    )
                    return hits, dense_enabled, reranker_failed
                except Exception as second_error:
                    if _is_semantic_failure(second_error):
                        reranker_failed = True
                        try:
                            hits = await self._execute_with_retries(
                                build_kwargs(use_vector=False, use_semantic=False)
                            )
                            return hits, dense_enabled, reranker_failed
                        except Exception as third_error:
                            raise _to_search_error(third_error) from third_error
                    raise _to_search_error(second_error) from second_error
            raise _to_search_error(first_error) from first_error

    def _build_query_kwargs(
        self,
        *,
        analysis: LexicalAnalysis,
        compiled_filter: CompiledSearchFilter,
        query_vector: list[float] | None,
        use_semantic: bool,
    ) -> dict[str, Any]:
        search_text = analysis.lexical_text or analysis.normalized_text
        kwargs: dict[str, Any] = {
            "search_text": search_text,
            "filter": compiled_filter.expression,
            "select": list(RESULT_SELECT_FIELDS),
            "top": self._config.search_candidate_limit,
            "include_total_count": False,
            "search_fields": [LEXICAL_FIELD_NAME],
            "search_mode": "any",
        }
        if use_semantic:
            kwargs["query_type"] = "semantic"
            kwargs["semantic_configuration_name"] = self._config.semantic_configuration_name
            kwargs["semantic_query"] = analysis.normalized_text
            kwargs["semantic_error_mode"] = "partial"
        if query_vector is not None:
            vector_query = VectorizedQuery(
                vector=[],
                k_nearest_neighbors=self._config.search_candidate_limit,
                fields=VECTOR_FIELD_NAME,
            )
            # Mapping assignment avoids per-float model serialization in the SDK constructor.
            vector_query["vector"] = query_vector
            kwargs["vector_queries"] = [vector_query]
            kwargs["vector_filter_mode"] = "preFilter"
        return kwargs

    async def _execute_with_retries(self, kwargs: dict[str, Any]) -> list[_RawHit]:
        attempts = self._config.search_max_retries + 1
        for attempt in range(attempts):
            try:
                return await self._issue_search(kwargs)
            except Exception as exc:
                if not _is_transient(exc) or attempt + 1 >= attempts:
                    raise
                code = error_code_for(exc)
                _LOGGER.warning(
                    "retrieval.search.retry",
                    extra={
                        "event": "retrieval.search.retry",
                        "outcome": "retrying",
                        "stage": "search",
                        "error_code": code,
                        "error_type": type(exc).__name__,
                        "attempt": attempt + 1,
                    },
                )
                record_retry(stage="retrieval", error_code=code)
                await asyncio.sleep(min(_RETRY_BASE_SECONDS * (2**attempt), _RETRY_MAX_SECONDS))
        raise SearchProviderError("search provider request failed")

    async def _issue_search(self, kwargs: dict[str, Any]) -> list[_RawHit]:
        async def collect() -> list[_RawHit]:
            paged = await self._search_client.search(**kwargs)
            raw_hits: list[_RawHit] = []
            async for item in paged:
                raw_hits.append(_to_raw_hit(item))
            return raw_hits

        return await asyncio.wait_for(collect(), timeout=self._config.search_timeout_seconds)

    async def _load_and_verify_index_identity(self) -> IndexIdentity:
        try:
            index = await asyncio.wait_for(
                self._index_client.get_index(self._config.index_name),
                timeout=self._config.search_timeout_seconds,
            )
        except ResourceNotFoundError as exc:
            raise SearchProviderError("search index is missing") from exc
        except Exception as exc:
            if _status_code(exc) == 404:
                raise SearchProviderError("search index is missing") from exc
            raise _to_search_error(exc) from exc
        try:
            identity = IndexIdentity.from_description(getattr(index, "description", None))
        except RetrievalConfigurationError as exc:
            raise SearchProviderError(str(exc)) from exc
        if identity.embedding_dimensions != self._config.embedding_dimensions:
            raise SearchProviderError(
                "index configuration mismatch: index embedding dimensions differ from configuration"
            )
        _verify_index_schema(index, config=self._config, identity=identity)
        return identity


def _verify_index_schema(
    index: SearchIndex,
    *,
    config: RetrievalConfig,
    identity: IndexIdentity,
) -> None:
    fields = {field.name: field for field in (getattr(index, "fields", None) or [])}
    missing = [name for name in INDEX_DOCUMENT_FIELDS if name not in fields]
    if missing:
        raise SearchProviderError("index configuration mismatch: index schema is missing fields")
    vector_field = fields.get(VECTOR_FIELD_NAME)
    if (
        vector_field is None
        or vector_field.vector_search_dimensions != identity.embedding_dimensions
    ):
        raise SearchProviderError(
            "index configuration mismatch: vector field dimensions differ from index identity"
        )
    vector_search = getattr(index, "vector_search", None)
    profiles = getattr(vector_search, "profiles", None) if vector_search is not None else None
    profile_names = {profile.name for profile in profiles or []}
    if VECTOR_PROFILE_NAME not in profile_names:
        raise SearchProviderError("index configuration mismatch: vector profile is missing")
    semantic_search = getattr(index, "semantic_search", None)
    configurations = getattr(semantic_search, "configurations", None) if semantic_search else None
    semantic_names = {configuration.name for configuration in configurations or []}
    if config.semantic_configuration_name not in semantic_names:
        raise SearchProviderError("index configuration mismatch: semantic configuration is missing")


def _verify_record_identity(record: SearchIndexRecord, identity: IndexIdentity) -> None:
    if record.embedding_model_id != identity.embedding_model_id:
        raise SearchProviderError(
            "index configuration mismatch: record embedding model differs from index identity"
        )
    if record.tokenizer_config_version != identity.tokenizer_config_version:
        raise SearchProviderError(
            "index configuration mismatch: record tokenizer configuration differs from index"
        )


def _to_raw_hit(item: Any) -> _RawHit:
    if isinstance(item, Mapping):
        document: dict[str, object] = {}
        for key, value in item.items():
            if isinstance(key, str):
                document[key] = value
        score = getattr(item, "score", None)
        if score is None:
            score = item.get("@search.score", item.get("score"))
        reranker_score = getattr(item, "reranker_score", None)
        if reranker_score is None:
            reranker_score = item.get(
                "@search.reranker_score",
                item.get("@search.rerankerScore", item.get("reranker_score")),
            )
        return _RawHit(
            document=document,
            score=_coerce_score(score),
            reranker_score=_coerce_score(reranker_score),
        )

    document = {}
    for field_name in RESULT_SELECT_FIELDS:
        if hasattr(item, field_name):
            document[field_name] = getattr(item, field_name)
    return _RawHit(
        document=document,
        score=_coerce_score(getattr(item, "score", None)),
        reranker_score=_coerce_score(getattr(item, "reranker_score", None)),
    )


def _coerce_score(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
        if math.isfinite(result):
            return result
    return None


def _status_code(exc: Exception) -> int | None:
    direct = getattr(exc, "status_code", None)
    if isinstance(direct, int):
        return direct
    response = getattr(exc, "response", None)
    response_status = getattr(response, "status_code", None)
    if isinstance(response_status, int):
        return response_status
    return None


def _is_transient(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    status = _status_code(exc)
    if status in (408, 429) or (status is not None and 500 <= status < 600):
        return True
    return type(exc).__name__ in {"ServiceRequestError", "ServiceResponseError"}


def _is_embedding_transient(exc: Exception) -> bool:
    return isinstance(exc, EmbeddingProviderError) or _is_transient(exc)


def _is_semantic_failure(exc: Exception) -> bool:
    lower_message = str(exc).lower()
    return any(token in lower_message for token in ("semantic", "reranker", "rerank", "ranker"))


def _is_vector_rejection(exc: Exception) -> bool:
    status = _status_code(exc)
    if status in (400, 422):
        return True
    lower_message = str(exc).lower()
    return "vector" in lower_message and "semantic" not in lower_message


def _to_search_error(exc: Exception) -> SearchProviderError:
    status = _status_code(exc)
    if isinstance(exc, TimeoutError):
        return SearchProviderError("search provider request timed out")
    if status is not None:
        return SearchProviderError(f"search provider request failed with status {status}")
    return SearchProviderError(f"search provider request failed: {type(exc).__name__}")


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000.0, 3)
