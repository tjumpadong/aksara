"""Retrieval orchestration with query validation and post-retrieval re-checks."""

import logging
import time
from collections.abc import Callable
from datetime import date, datetime

from opentelemetry import trace

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import SearchResult, UserContext
from aksara.interfaces.repository import DocumentRepository
from aksara.interfaces.search import SearchProvider, SearchQuery
from aksara.middleware import correlation_context, resolve_correlation_id
from aksara.observability.fields import error_code_for
from aksara.observability.metrics import record_error, record_retrieval
from aksara.retrieval.authorization import AuthorizationPolicy, is_effective
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.filters import business_date_for
from aksara.retrieval.normalization import normalize_display_text
from aksara.retrieval.ranking import assign_sequential_ranks

_LOGGER = logging.getLogger("aksara.retrieval")
_TRACER = trace.get_tracer("aksara.retrieval")


class RetrievalOrchestrator:
    """Coordinate query normalization, search, and current-authorization checks.

    The search provider enforces authorization inside the search query. This
    orchestrator additionally validates the normalized query, avoids calling the
    provider for callers without a query scope, and re-checks each result
    against current repository state when a repository is provided.
    """

    def __init__(
        self,
        *,
        search_provider: SearchProvider,
        config: RetrievalConfig,
        repository: DocumentRepository | None = None,
        policy: AuthorizationPolicy | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._search_provider = search_provider
        self._config = config
        self._repository = repository
        self._policy = policy if policy is not None else AuthorizationPolicy()
        self._clock = clock

    async def search(
        self,
        query: str,
        user_context: UserContext,
        *,
        limit: int | None = None,
    ) -> list[SearchResult]:
        """Return authorized, ranked results for a normalized query."""
        started = time.perf_counter()
        resolved_request_id = resolve_correlation_id()
        with (
            correlation_context(resolved_request_id),
            _TRACER.start_as_current_span(
                "retrieval.query", record_exception=False, set_status_on_exception=False
            ) as span,
        ):
            span.set_attribute("request.id", resolved_request_id)
            try:
                results = await self._search(query, user_context, limit=limit)
            except Exception as error:
                duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
                code = error_code_for(error)
                span.set_attribute("retrieval.outcome", "error")
                span.set_attribute("retrieval.error_code", code)
                _LOGGER.error(
                    "retrieval.failed",
                    extra={
                        "event": "retrieval.failed",
                        "outcome": "error",
                        "error_code": code,
                        "error_type": type(error).__name__,
                        "duration_ms": duration_ms,
                    },
                )
                record_retrieval(duration_ms=duration_ms, result_count=0, outcome="error")
                record_error(stage="retrieval", error_code=code)
                raise
            duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
            result_count = len(results)
            outcome = "ok" if result_count else "empty"
            span.set_attribute("retrieval.outcome", outcome)
            span.set_attribute("retrieval.result_count", result_count)
            _LOGGER.info(
                "retrieval.completed",
                extra={
                    "event": "retrieval.completed",
                    "outcome": outcome,
                    "result_count": result_count,
                    "duration_ms": duration_ms,
                },
            )
            record_retrieval(
                duration_ms=duration_ms,
                result_count=result_count,
                outcome=outcome,
            )
            return results

    async def _search(
        self,
        query: str,
        user_context: UserContext,
        *,
        limit: int | None = None,
    ) -> list[SearchResult]:
        if len(query) > 2000:
            raise ValueError("query must be at most 2000 characters")
        normalized_query = normalize_display_text(query)
        if not normalized_query:
            raise ValueError("query must contain non-whitespace characters")
        resolved_limit = self._config.retrieval_result_limit if limit is None else limit
        search_query = SearchQuery(
            query=normalized_query,
            user_context=user_context,
            limit=resolved_limit,
        )

        if not user_context.principal_id.strip() or not self._policy.has_query_role(user_context):
            return []

        raw_results = await self._search_provider.search(search_query)
        business_date = self._business_date()
        retained: list[SearchResult] = []
        for result in raw_results:
            verified = await self._verify_result(result, user_context, business_date)
            if verified is not None:
                retained.append(verified)
        return assign_sequential_ranks(retained[:resolved_limit])

    async def _verify_result(
        self,
        result: SearchResult,
        user_context: UserContext,
        business_date: date,
    ) -> SearchResult | None:
        metadata = result.document_metadata
        if self._repository is not None:
            version = await self._repository.get_version(result.chunk.version_id)
            if version is None:
                return None
            if version.document_id != result.chunk.document_id:
                return None
            if version.version != result.chunk.version:
                return None
            if version.status is not DocumentStatus.ACTIVE:
                return None
            metadata = version.metadata
        if not self._policy.can_read_metadata(metadata, user_context):
            return None
        if not is_effective(metadata, business_date):
            return None
        return result.model_copy(update={"document_metadata": metadata})

    def _business_date(self) -> date:
        now = self._clock() if self._clock is not None else datetime.now(self._config.timezone)
        return business_date_for(self._config.timezone, now)
