"""Test doubles for the Azure AI Search SDK surface used by the adapter."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents.indexes.models import SearchIndex

SearchHandler = Callable[[dict[str, Any]], Sequence["FakeSearchHit"]]


@dataclass(frozen=True)
class FakeIndexingResult:
    key: str
    succeeded: bool = True
    status_code: int = 200
    error_message: str | None = None


class FakeSearchHit(dict[str, object]):
    """Dictionary-shaped hit mirroring the SDK result attributes."""

    def __init__(
        self,
        document: dict[str, object],
        *,
        score: float | None = 1.0,
        reranker_score: float | None = None,
    ) -> None:
        super().__init__(document)
        self.score = score
        self.reranker_score = reranker_score


class FakePagedResults:
    def __init__(self, items: Sequence[FakeSearchHit]) -> None:
        self._items = list(items)
        self._index = 0

    def __aiter__(self) -> "FakePagedResults":
        return self

    async def __anext__(self) -> FakeSearchHit:
        if self._index >= len(self._items):
            raise StopAsyncIteration
        item = self._items[self._index]
        self._index += 1
        return item


class FakeSearchError(Exception):
    """Provider-shaped exception with an optional HTTP status code."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class FakeSearchClient:
    def __init__(
        self,
        *,
        search_handler: SearchHandler | None = None,
        upload_results: Sequence[FakeIndexingResult] | None = None,
        upload_error: Exception | None = None,
    ) -> None:
        self.search_calls: list[dict[str, Any]] = []
        self.upload_calls: list[list[dict[str, object]]] = []
        self._search_handler = search_handler
        self._upload_results = upload_results
        self._upload_error = upload_error
        self.uploaded_documents: dict[str, dict[str, object]] = {}

    def set_search_handler(self, handler: SearchHandler | None) -> None:
        self._search_handler = handler

    async def search(self, **kwargs: Any) -> FakePagedResults:
        self.search_calls.append(dict(kwargs))
        if self._search_handler is None:
            return FakePagedResults([])
        return FakePagedResults(self._search_handler(kwargs))

    async def upload_documents(
        self,
        documents: Sequence[dict[str, object]],
    ) -> list[FakeIndexingResult]:
        batch = list(documents)
        self.upload_calls.append(batch)
        if self._upload_error is not None:
            raise self._upload_error
        for document in batch:
            self.uploaded_documents[str(document["chunk_id"])] = dict(document)
        if self._upload_results is not None:
            return list(self._upload_results)
        return [FakeIndexingResult(key=str(document["chunk_id"])) for document in batch]


class FakeIndexClient:
    def __init__(self, *, index: SearchIndex | None = None) -> None:
        self.index = index
        self.created_indices: list[SearchIndex] = []

    async def get_index(self, name: str) -> SearchIndex:
        if self.index is None:
            raise ResourceNotFoundError(f"index {name} not found")
        return self.index

    async def create_or_update_index(self, index: SearchIndex) -> SearchIndex:
        self.created_indices.append(index)
        self.index = index
        return index
