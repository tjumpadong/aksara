"""Retrieval orchestration with query validation and post-retrieval re-checks."""

from collections.abc import Callable
from datetime import date, datetime

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import SearchResult, UserContext
from aksara.interfaces.repository import DocumentRepository
from aksara.interfaces.search import SearchProvider, SearchQuery
from aksara.retrieval.authorization import AuthorizationPolicy, is_effective
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.filters import business_date_for
from aksara.retrieval.normalization import normalize_display_text
from aksara.retrieval.ranking import assign_sequential_ranks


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
