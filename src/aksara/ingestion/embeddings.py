"""Embedding batch integration and vector/model verification."""

import logging
import math
import time
from collections.abc import Sequence
from dataclasses import dataclass

from opentelemetry import trace

from aksara.domain.errors import EmbeddingProviderError
from aksara.domain.models import DocumentChunk, DocumentMetadata
from aksara.ingestion.errors import EmbeddingModelMismatchError, IngestionConfigurationError
from aksara.interfaces.embeddings import EmbeddingProvider
from aksara.interfaces.search import IndexedChunk
from aksara.observability.fields import error_code_for
from aksara.observability.metrics import record_embedding, record_error

_LOGGER = logging.getLogger("aksara.ingestion")
_TRACER = trace.get_tracer("aksara.ingestion")

DEFAULT_EMBEDDING_MODEL_ID = "text-embedding-3-large"
DEFAULT_EMBEDDING_DIMENSIONS = 3072
DEFAULT_EMBEDDING_BATCH_SIZE = 32


@dataclass(frozen=True)
class EmbeddingSettings:
    """Pinned embedding identity and batching configuration."""

    model_id: str = DEFAULT_EMBEDDING_MODEL_ID
    dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS
    batch_size: int = DEFAULT_EMBEDDING_BATCH_SIZE

    def __post_init__(self) -> None:
        if not self.model_id or len(self.model_id) > 200:
            raise IngestionConfigurationError("embedding model_id must be 1 to 200 characters")
        if self.dimensions < 1:
            raise IngestionConfigurationError("embedding dimensions must be positive")
        if self.batch_size < 1:
            raise IngestionConfigurationError("embedding batch_size must be positive")


class EmbeddingBatcher:
    """Embed chunk texts in bounded batches and verify provider identity."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        *,
        model_id: str = DEFAULT_EMBEDDING_MODEL_ID,
        dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS,
        batch_size: int = DEFAULT_EMBEDDING_BATCH_SIZE,
    ) -> None:
        self._provider = provider
        self._settings = EmbeddingSettings(
            model_id=model_id,
            dimensions=dimensions,
            batch_size=batch_size,
        )

    @property
    def settings(self) -> EmbeddingSettings:
        return self._settings

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one verified vector per input text in input order."""

        items = list(texts)
        if not items:
            return []
        batch_size = self._settings.batch_size
        batch_count = (len(items) + batch_size - 1) // batch_size
        started = time.perf_counter()
        with _TRACER.start_as_current_span(
            "embedding.generate", record_exception=False, set_status_on_exception=False
        ) as span:
            span.set_attribute("embedding.model_id", self._settings.model_id)
            span.set_attribute("embedding.input_count", len(items))
            span.set_attribute("embedding.batch_count", batch_count)
            vectors: list[list[float]] = []
            try:
                for start in range(0, len(items), batch_size):
                    batch = items[start : start + batch_size]
                    result = await self._provider.embed(batch)
                    if result.model_id != self._settings.model_id:
                        raise EmbeddingModelMismatchError(
                            "embedding model id does not match configuration"
                        )
                    if result.dimensions != self._settings.dimensions:
                        raise EmbeddingModelMismatchError(
                            "embedding dimensions do not match configuration"
                        )
                    if len(result.vectors) != len(batch):
                        raise EmbeddingProviderError(
                            "embedding provider returned an unexpected vector count"
                        )
                    for vector in result.vectors:
                        if len(vector) != self._settings.dimensions:
                            raise EmbeddingModelMismatchError(
                                "embedding vector dimensions do not match configuration"
                            )
                        if any(not math.isfinite(value) for value in vector):
                            raise EmbeddingProviderError(
                                "embedding provider returned a non-finite value"
                            )
                        vectors.append(list(vector))
            except Exception as error:
                duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
                code = error_code_for(error)
                span.set_attribute("embedding.outcome", "error")
                span.set_attribute("embedding.error_code", code)
                _LOGGER.error(
                    "embedding.failed",
                    extra={
                        "event": "embedding.failed",
                        "outcome": "error",
                        "stage": "embedding",
                        "error_code": code,
                        "error_type": type(error).__name__,
                        "model_id": self._settings.model_id,
                        "input_count": len(items),
                        "batch_count": batch_count,
                        "duration_ms": duration_ms,
                    },
                )
                record_embedding(
                    duration_ms=duration_ms,
                    model_id=self._settings.model_id,
                    outcome="error",
                )
                record_error(stage="embedding", error_code=code)
                raise
            duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
            span.set_attribute("embedding.outcome", "success")
            _LOGGER.info(
                "embedding.completed",
                extra={
                    "event": "embedding.completed",
                    "outcome": "success",
                    "stage": "embedding",
                    "model_id": self._settings.model_id,
                    "input_count": len(items),
                    "batch_count": batch_count,
                    "duration_ms": duration_ms,
                },
            )
            record_embedding(
                duration_ms=duration_ms,
                model_id=self._settings.model_id,
                outcome="success",
            )
            return vectors

    async def embed_chunks(self, chunks: Sequence[DocumentChunk]) -> list[list[float]]:
        """Embed chunk texts in reading order."""

        return await self.embed_texts([chunk.text for chunk in chunks])


def build_indexed_chunks(
    chunks: Sequence[DocumentChunk],
    document_metadata: DocumentMetadata,
    vectors: Sequence[Sequence[float]],
    *,
    embedding_model_id: str,
) -> list[IndexedChunk]:
    """Pair chunks with metadata, vectors, and the embedding model identity."""

    if len(chunks) != len(vectors):
        raise EmbeddingProviderError("embedding count does not match chunk count")
    return [
        IndexedChunk(
            chunk=chunk,
            document_metadata=document_metadata,
            embedding=list(vector),
            embedding_model_id=embedding_model_id,
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
