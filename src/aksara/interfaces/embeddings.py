"""Embedding provider interface."""

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, Field


class EmbeddingResult(BaseModel):
    """Vectors in input order with the shared model identifier."""

    vectors: list[list[float]]
    model_id: str = Field(min_length=1, max_length=200)
    dimensions: int = Field(gt=0)


class EmbeddingProvider(Protocol):
    """Embed chunk texts and query texts using the same model and preprocessing."""

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        """Return one vector per input text; provider errors raise a typed error."""
        ...
