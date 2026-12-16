from collections.abc import Sequence

from aksara.interfaces.embeddings import EmbeddingResult
from tests.support.vectors import MAX_DIMENSION, deterministic_vector


class MockEmbeddingProvider:
    def __init__(
        self,
        *,
        dimension: int = 8,
        model_id: str = "fake-embedding-v1",
        fail_with: Exception | None = None,
    ) -> None:
        if dimension < 1 or dimension > MAX_DIMENSION:
            raise ValueError(f"dimension must be between 1 and {MAX_DIMENSION}")
        self._dimension = dimension
        self._model_id = model_id
        self._fail_with = fail_with
        self.requests: list[tuple[str, ...]] = []

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        batch = tuple(texts)
        self.requests.append(batch)
        if self._fail_with is not None:
            raise self._fail_with
        vectors = [list(deterministic_vector(text, dimension=self._dimension)) for text in batch]
        return EmbeddingResult(
            vectors=vectors,
            model_id=self._model_id,
            dimensions=self._dimension,
        )
