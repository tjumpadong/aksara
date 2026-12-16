"""Azure OpenAI chat completion adapter behind the LLMProvider contract."""

from dataclasses import dataclass
from typing import Protocol, assert_never

from azure.core.exceptions import AzureError
from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
from openai import AsyncAzureOpenAI, OpenAIError
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)

from aksara.config import Settings
from aksara.domain.errors import LLMProviderError
from aksara.interfaces.llm import FinishReason, LLMMessage, LLMRequest, LLMResponse

_COGNITIVE_SERVICES_SCOPE = "https://cognitiveservices.azure.com/.default"


@dataclass(frozen=True, slots=True)
class RawCompletion:
    """Provider response fields normalized away from SDK types."""

    text: str
    finish_reason: str | None
    input_tokens: int
    output_tokens: int


class CompletionTransport(Protocol):
    """Boundary that performs a single chat completion call."""

    async def complete(
        self,
        request: LLMRequest,
        *,
        deployment: str,
        timeout_seconds: float,
    ) -> RawCompletion:
        """Perform one provider call and return normalized completion fields."""
        ...


def _to_sdk_message(message: LLMMessage) -> ChatCompletionMessageParam:
    match message.role:
        case "system":
            return ChatCompletionSystemMessageParam(role="system", content=message.content)
        case "user":
            return ChatCompletionUserMessageParam(role="user", content=message.content)
        case "assistant":
            return ChatCompletionAssistantMessageParam(role="assistant", content=message.content)
        case unreachable:
            assert_never(unreachable)


def _map_finish_reason(value: str | None) -> FinishReason:
    match value:
        case "stop":
            return FinishReason.STOP
        case "length":
            return FinishReason.LENGTH
        case "content_filter":
            return FinishReason.CONTENT_FILTER
        case _:
            return FinishReason.OTHER


class AzureCompletionTransport:
    """Thin transport around AsyncAzureOpenAI chat completions."""

    def __init__(self, client: AsyncAzureOpenAI) -> None:
        self._client = client

    async def complete(
        self,
        request: LLMRequest,
        *,
        deployment: str,
        timeout_seconds: float,
    ) -> RawCompletion:
        completion = await self._client.chat.completions.create(
            model=deployment,
            messages=[_to_sdk_message(message) for message in request.messages],
            max_completion_tokens=request.max_output_tokens,
            temperature=request.temperature,
            timeout=timeout_seconds,
        )
        return _raw_completion(completion)


def _raw_completion(completion: ChatCompletion) -> RawCompletion:
    text = ""
    finish_reason: str | None = None
    if completion.choices:
        choice = completion.choices[0]
        text = choice.message.content or ""
        finish_reason = choice.finish_reason
    usage = completion.usage
    return RawCompletion(
        text=text,
        finish_reason=finish_reason,
        input_tokens=0 if usage is None else usage.prompt_tokens,
        output_tokens=0 if usage is None else usage.completion_tokens,
    )


class AzureOpenAILLMProvider:
    """LLMProvider implementation for Azure OpenAI chat completions."""

    def __init__(
        self,
        *,
        endpoint: str,
        deployment: str,
        api_version: str,
        timeout_seconds: float = 20.0,
        transport: CompletionTransport | None = None,
        model_id: str | None = None,
    ) -> None:
        if not endpoint.strip():
            raise ValueError("endpoint must be non-empty")
        if not deployment.strip():
            raise ValueError("deployment must be non-empty")
        if not api_version.strip():
            raise ValueError("api_version must be non-empty")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._deployment = deployment
        self._timeout_seconds = timeout_seconds
        self._model_id = model_id or f"azure-openai/{deployment}"
        if transport is not None:
            self._transport = transport
        else:
            credential = DefaultAzureCredential()
            token_provider = get_bearer_token_provider(
                credential,
                _COGNITIVE_SERVICES_SCOPE,
            )
            client = AsyncAzureOpenAI(
                azure_endpoint=endpoint,
                azure_deployment=deployment,
                api_version=api_version,
                azure_ad_token_provider=token_provider,
                timeout=timeout_seconds,
                max_retries=0,
            )
            self._transport = AzureCompletionTransport(client)

    @property
    def model_id(self) -> str:
        return self._model_id

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: CompletionTransport | None = None,
    ) -> "AzureOpenAILLMProvider":
        """Build the adapter from settings, failing on missing required values."""
        if settings.azure_openai_endpoint is None:
            raise ValueError("AZURE_OPENAI_ENDPOINT must be configured for the LLM provider")
        api_version = settings.azure_openai_api_version
        if api_version is None or not api_version.strip():
            raise ValueError("AZURE_OPENAI_API_VERSION must be configured for the LLM provider")
        return cls(
            endpoint=str(settings.azure_openai_endpoint),
            deployment=settings.azure_openai_chat_deployment,
            api_version=api_version,
            timeout_seconds=settings.aksara_llm_timeout_seconds,
            transport=transport,
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate one completion, mapping provider failures to LLMProviderError."""
        try:
            raw = await self._transport.complete(
                request,
                deployment=self._deployment,
                timeout_seconds=self._timeout_seconds,
            )
        except (OpenAIError, AzureError, TimeoutError) as error:
            raise LLMProviderError("LLM provider request failed.") from error
        return LLMResponse(
            text=raw.text,
            model_id=self._model_id,
            input_tokens=raw.input_tokens,
            output_tokens=raw.output_tokens,
            finish_reason=_map_finish_reason(raw.finish_reason),
        )
