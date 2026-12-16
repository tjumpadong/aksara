import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from aksara.config import Settings
from aksara.domain.errors import EmbeddingProviderError
from aksara.ingestion.embeddings import EmbeddingBatcher, build_indexed_chunks
from aksara.ingestion.errors import EmbeddingModelMismatchError
from aksara.interfaces.embeddings import EmbeddingResult
from aksara.providers.embeddings import AzureOpenAIEmbeddingProvider
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.support.builders import make_chunk, make_metadata


def test_batches_embeddings_and_preserves_input_order() -> None:
    provider = MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1")
    batcher = EmbeddingBatcher(
        provider,
        model_id="fake-embedding-v1",
        dimensions=4,
        batch_size=2,
    )
    texts = ["one", "two", "three", "four", "five"]

    vectors = asyncio.run(batcher.embed_texts(texts))

    assert [len(batch) for batch in provider.requests] == [2, 2, 1]
    assert len(vectors) == 5
    assert all(len(vector) == 4 for vector in vectors)
    assert vectors[0] == asyncio.run(provider.embed(["one"])).vectors[0]


def test_embedding_batcher_does_not_call_provider_for_empty_input() -> None:
    provider = MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1")
    batcher = EmbeddingBatcher(provider, model_id="fake-embedding-v1", dimensions=4)

    assert asyncio.run(batcher.embed_texts([])) == []
    assert provider.requests == []


def test_embedding_model_and_dimension_mismatch_fail_closed() -> None:
    model_provider = MockEmbeddingProvider(dimension=4, model_id="different")
    model_batcher = EmbeddingBatcher(
        model_provider,
        model_id="fake-embedding-v1",
        dimensions=4,
    )
    with pytest.raises(EmbeddingModelMismatchError) as model_error:
        asyncio.run(model_batcher.embed_texts(["text"]))
    assert model_error.value.code == "embedding_model_mismatch"

    dimension_provider = MockEmbeddingProvider(dimension=8, model_id="fake-embedding-v1")
    dimension_batcher = EmbeddingBatcher(
        dimension_provider,
        model_id="fake-embedding-v1",
        dimensions=4,
    )
    with pytest.raises(EmbeddingModelMismatchError):
        asyncio.run(dimension_batcher.embed_texts(["text"]))


class _WrongCountProvider:
    async def embed(self, texts: Any) -> EmbeddingResult:
        return EmbeddingResult(
            vectors=[[0.1, 0.2]],
            model_id="pinned-model",
            dimensions=2,
        )


def test_embedding_vector_count_mismatch_is_provider_error() -> None:
    batcher = EmbeddingBatcher(
        _WrongCountProvider(),
        model_id="pinned-model",
        dimensions=2,
        batch_size=2,
    )
    with pytest.raises(EmbeddingProviderError):
        asyncio.run(batcher.embed_texts(["one", "two"]))


def test_build_indexed_chunks_pairs_metadata_and_vectors() -> None:
    chunks = [make_chunk(chunk_id="chk-1"), make_chunk(chunk_id="chk-2")]
    metadata = make_metadata()

    indexed = build_indexed_chunks(
        chunks,
        metadata,
        [[0.1, 0.2], [0.3, 0.4]],
        embedding_model_id="pinned-model",
    )

    assert [item.chunk.chunk_id for item in indexed] == ["chk-1", "chk-2"]
    assert all(item.document_metadata == metadata for item in indexed)
    assert indexed[0].embedding == [0.1, 0.2]
    assert indexed[0].embedding_model_id == "pinned-model"


def test_build_indexed_chunks_rejects_count_mismatch() -> None:
    with pytest.raises(EmbeddingProviderError):
        build_indexed_chunks(
            [make_chunk()],
            make_metadata(),
            [],
            embedding_model_id="pinned-model",
        )


class _FakeOpenAIEmbeddings:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.response


class _FakeOpenAIClient:
    def __init__(self, response: Any) -> None:
        self.embeddings = _FakeOpenAIEmbeddings(response)


def test_azure_openai_provider_sorts_response_by_index() -> None:
    response = SimpleNamespace(
        data=[
            SimpleNamespace(index=1, embedding=[0.3, 0.4]),
            SimpleNamespace(index=0, embedding=[0.1, 0.2]),
        ]
    )
    client = _FakeOpenAIClient(response)
    provider = AzureOpenAIEmbeddingProvider(
        deployment="embedding",
        model_id="pinned-model",
        dimensions=2,
        client=client,
    )

    result = asyncio.run(provider.embed(["first", "second"]))

    assert result.vectors == [[0.1, 0.2], [0.3, 0.4]]
    assert result.model_id == "pinned-model"
    assert result.dimensions == 2
    assert client.embeddings.calls[0]["input"] == ["first", "second"]
    assert client.embeddings.calls[0]["dimensions"] == 2


def test_azure_openai_provider_rejects_wrong_dimensions_and_empty_is_noop() -> None:
    client = _FakeOpenAIClient(
        SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[0.1, 0.2])])
    )
    provider = AzureOpenAIEmbeddingProvider(
        deployment="embedding",
        model_id="pinned-model",
        dimensions=3,
        client=client,
    )
    empty_provider = AzureOpenAIEmbeddingProvider(
        deployment="embedding",
        model_id="pinned-model",
        dimensions=2,
        client=client,
    )

    with pytest.raises(EmbeddingModelMismatchError):
        asyncio.run(provider.embed(["text"]))
    assert asyncio.run(empty_provider.embed([])).vectors == []
    assert len(client.embeddings.calls) == 1


class _FailingOpenAIEmbeddings:
    async def create(self, **kwargs: Any) -> Any:
        raise RuntimeError("provider secret detail")


class _FailingOpenAIClient:
    embeddings = _FailingOpenAIEmbeddings()


def test_azure_openai_provider_wraps_failures_without_leaking_details() -> None:
    provider = AzureOpenAIEmbeddingProvider(
        deployment="embedding",
        model_id="pinned-model",
        dimensions=2,
        client=_FailingOpenAIClient(),
    )
    with pytest.raises(EmbeddingProviderError) as error:
        asyncio.run(provider.embed(["text"]))

    assert "secret detail" not in error.value.message


def test_azure_openai_provider_from_settings_uses_configured_dimensions() -> None:
    response = SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[0.1, 0.2])])
    client = _FakeOpenAIClient(response)
    settings = Settings(
        azure_openai_endpoint="https://example.openai.azure.com",
        aksara_embedding_dimensions=2,
    )

    provider = AzureOpenAIEmbeddingProvider.from_settings(settings, client=client)
    result = asyncio.run(provider.embed(["text"]))

    assert result.dimensions == 2
    assert client.embeddings.calls[0]["dimensions"] == 2
