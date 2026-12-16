from collections.abc import Callable, Sequence

from aksara.domain.models import SearchResult, UserContext
from aksara.interfaces.search import IndexedChunk, SearchQuery

AuthorizationFilter = Callable[[SearchResult, UserContext], bool]


class MockSearchProvider:
    def __init__(
        self,
        results: Sequence[SearchResult] = (),
        *,
        authorization: AuthorizationFilter | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        self._results = tuple(results)
        self._authorization = authorization
        self._fail_with = fail_with
        self._indexed: dict[str, IndexedChunk] = {}
        self.queries: list[SearchQuery] = []

    @property
    def indexed_chunks(self) -> tuple[IndexedChunk, ...]:
        return tuple(self._indexed[chunk_id] for chunk_id in sorted(self._indexed))

    async def index_chunks(self, chunks: Sequence[IndexedChunk]) -> None:
        if self._fail_with is not None:
            raise self._fail_with
        for item in chunks:
            self._indexed[item.chunk.chunk_id] = item

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        self.queries.append(query)
        if self._fail_with is not None:
            raise self._fail_with
        candidates = [
            result
            for result in self._results
            if self._authorization is None or self._authorization(result, query.user_context)
        ]
        ordered = sorted(
            candidates,
            key=lambda result: (-result.score, result.chunk.chunk_id),
        )
        return [
            result.model_copy(update={"rank": rank})
            for rank, result in enumerate(ordered[: query.limit], start=1)
        ]
