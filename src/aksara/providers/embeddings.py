"""Concrete Azure OpenAI embedding provider adapter."""

import inspect
from collections.abc import Sequence
from typing import Any

from aksara.config import Settings
from aksara.domain.errors import EmbeddingProviderError
from aksara.ingestion.errors import EmbeddingModelMismatchError, IngestionConfigurationError
from aksara.interfaces.embeddings import EmbeddingResult

_DEFAULT_AZURE_OPENAI_API_VERSION = "2024-10-21"
_COGNITIVE_SERVICES_SCOPE = "https://cognitiveservices.azure.com/.default"


class AzureOpenAIEmbeddingProvider:
    """Embed texts through an Azure OpenAI deployment using Entra identity.

    The OpenAI client is injected in tests; production construction is lazy so
    importing this module (or configuring the API) does not make network calls.
    """

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        credential: Any | None = None,
        client: Any | None = None,
        model_id: str = "text-embedding-3-large",
        dimensions: int | None = None,
    ) -> "AzureOpenAIEmbeddingProvider":
        """Build from existing `Settings` fields without modifying shared config."""

        endpoint = settings.azure_openai_endpoint
        return cls(
            endpoint=str(endpoint) if endpoint is not None else None,
            deployment=settings.azure_openai_embedding_deployment,
            api_version=settings.azure_openai_api_version,
            model_id=model_id,
            dimensions=(settings.aksara_embedding_dimensions if dimensions is None else dimensions),
            credential=credential,
            client=client,
        )

    def __init__(
        self,
        *,
        deployment: str = "embedding",
        model_id: str = "text-embedding-3-large",
        dimensions: int = 3072,
        endpoint: str | None = None,
        api_version: str | None = None,
        credential: Any | None = None,
        client: Any | None = None,
    ) -> None:
        if not deployment:
            raise IngestionConfigurationError("embedding deployment is required")
        if dimensions < 1:
            raise IngestionConfigurationError("embedding dimensions must be positive")
        self._deployment = deployment
        self._model_id = model_id
        self._dimensions = dimensions
        self._endpoint = endpoint
        self._api_version = api_version
        self._credential = credential
        self._client = client

    async def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._endpoint:
            raise IngestionConfigurationError("Azure OpenAI endpoint is required for embeddings")
        from azure.identity.aio import DefaultAzureCredential
        from openai import AsyncAzureOpenAI

        credential = self._credential or DefaultAzureCredential()
        self._credential = credential

        async def token_provider() -> str:
            token = credential.get_token(_COGNITIVE_SERVICES_SCOPE)
            if inspect.isawaitable(token):
                token = await token
            return str(token.token)

        self._client = AsyncAzureOpenAI(
            azure_endpoint=self._endpoint,
            azure_deployment=self._deployment,
            api_version=self._api_version or _DEFAULT_AZURE_OPENAI_API_VERSION,
            azure_ad_token_provider=token_provider,
        )
        return self._client

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        items = list(texts)
        if not items:
            return EmbeddingResult(
                vectors=[],
                model_id=self._model_id,
                dimensions=self._dimensions,
            )
        client = await self._get_client()
        try:
            response = client.embeddings.create(
                model=self._deployment,
                input=items,
                dimensions=self._dimensions,
            )
            if inspect.isawaitable(response):
                response = await response
        except Exception as error:
            raise EmbeddingProviderError("embedding provider request failed") from error

        data = list(getattr(response, "data", None) or [])
        if len(data) != len(items):
            raise EmbeddingProviderError("embedding provider returned an unexpected vector count")
        if all(hasattr(item, "index") for item in data):
            data.sort(key=lambda item: int(item.index))
        vectors = [list(item.embedding) for item in data]
        if any(len(vector) != self._dimensions for vector in vectors):
            raise EmbeddingModelMismatchError(
                "embedding vector dimensions do not match configuration"
            )
        return EmbeddingResult(
            vectors=vectors,
            model_id=self._model_id,
            dimensions=self._dimensions,
        )
