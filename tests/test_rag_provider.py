import asyncio

import pytest
from azure.core.exceptions import AzureError
from openai import OpenAIError
from openai.types.chat import ChatCompletion

from aksara.config import Settings
from aksara.domain.errors import LLMProviderError
from aksara.interfaces.llm import FinishReason, LLMMessage, LLMRequest
from aksara.providers.azure_openai import (
    AzureOpenAILLMProvider,
    RawCompletion,
    _raw_completion,
    _to_sdk_message,
)


class _FakeTransport:
    def __init__(
        self,
        *,
        result: RawCompletion | None = None,
        error: Exception | None = None,
    ) -> None:
        self._result = result or RawCompletion(
            text="Grounded [C1].",
            finish_reason="stop",
            input_tokens=12,
            output_tokens=5,
        )
        self._error = error
        self.calls: list[tuple[LLMRequest, str, float]] = []

    async def complete(
        self,
        request: LLMRequest,
        *,
        deployment: str,
        timeout_seconds: float,
    ) -> RawCompletion:
        self.calls.append((request, deployment, timeout_seconds))
        if self._error is not None:
            raise self._error
        return self._result


def _request() -> LLMRequest:
    return LLMRequest(
        messages=[
            LLMMessage(role="system", content="system"),
            LLMMessage(role="user", content="question"),
        ],
        max_output_tokens=800,
        temperature=0.0,
    )


def test_azure_openai_provider_maps_request_response_and_usage() -> None:
    transport = _FakeTransport()
    provider = AzureOpenAILLMProvider(
        endpoint="https://example.openai.azure.com",
        deployment="chat-test",
        api_version="2024-10-21",
        timeout_seconds=5.0,
        transport=transport,
    )
    request = _request()

    response = asyncio.run(provider.generate(request))

    assert transport.calls == [(request, "chat-test", 5.0)]
    assert response.text == "Grounded [C1]."
    assert response.model_id == "azure-openai/chat-test"
    assert response.input_tokens == 12
    assert response.output_tokens == 5
    assert response.finish_reason is FinishReason.STOP


@pytest.mark.parametrize(
    ("raw_finish_reason", "expected"),
    [
        ("stop", FinishReason.STOP),
        ("length", FinishReason.LENGTH),
        ("content_filter", FinishReason.CONTENT_FILTER),
        ("tool_calls", FinishReason.OTHER),
        (None, FinishReason.OTHER),
    ],
)
def test_azure_openai_provider_normalizes_finish_reasons(
    raw_finish_reason: str | None,
    expected: FinishReason,
) -> None:
    transport = _FakeTransport(
        result=RawCompletion(
            text="text",
            finish_reason=raw_finish_reason,
            input_tokens=1,
            output_tokens=1,
        )
    )
    provider = AzureOpenAILLMProvider(
        endpoint="https://example.openai.azure.com",
        deployment="chat",
        api_version="2024-10-21",
        transport=transport,
    )

    response = asyncio.run(provider.generate(_request()))

    assert response.finish_reason is expected


@pytest.mark.parametrize(
    "error",
    [
        OpenAIError("secret-provider-payload"),
        AzureError("secret-provider-payload"),
        TimeoutError("secret-provider-payload"),
    ],
)
def test_azure_openai_provider_maps_provider_failures(error: Exception) -> None:
    provider = AzureOpenAILLMProvider(
        endpoint="https://example.openai.azure.com",
        deployment="chat",
        api_version="2024-10-21",
        transport=_FakeTransport(error=error),
    )

    with pytest.raises(LLMProviderError) as raised:
        asyncio.run(provider.generate(_request()))

    assert raised.value.code == "llm_provider_unavailable"
    assert "secret-provider-payload" not in str(raised.value)


def test_azure_openai_provider_from_settings_requires_named_settings() -> None:
    missing_endpoint = Settings(
        _env_file=None,
        app_env="test",
        azure_openai_endpoint=None,
        azure_openai_api_version="2024-10-21",
    )
    with pytest.raises(ValueError, match="AZURE_OPENAI_ENDPOINT"):
        AzureOpenAILLMProvider.from_settings(missing_endpoint)

    missing_version = Settings(
        _env_file=None,
        app_env="test",
        azure_openai_endpoint="https://example.openai.azure.com",
        azure_openai_api_version=None,
    )
    with pytest.raises(ValueError, match="AZURE_OPENAI_API_VERSION"):
        AzureOpenAILLMProvider.from_settings(missing_version)


def test_azure_openai_provider_from_settings_builds_configured_model() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        azure_openai_endpoint="https://example.openai.azure.com",
        azure_openai_api_version="2024-10-21",
        azure_openai_chat_deployment="chat-deploy",
        aksara_llm_timeout_seconds=7.0,
    )
    transport = _FakeTransport()

    provider = AzureOpenAILLMProvider.from_settings(settings, transport=transport)
    response = asyncio.run(provider.generate(_request()))

    assert provider.model_id == "azure-openai/chat-deploy"
    assert response.model_id == "azure-openai/chat-deploy"
    assert transport.calls[0][1] == "chat-deploy"
    assert transport.calls[0][2] == 7.0


def test_raw_completion_maps_sdk_chat_completion_fields() -> None:
    completion = ChatCompletion.model_validate(
        {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "test-model",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "length",
                    "message": {"role": "assistant", "content": "partial answer"},
                }
            ],
            "usage": {"prompt_tokens": 21, "completion_tokens": 9, "total_tokens": 30},
        }
    )

    raw = _raw_completion(completion)

    assert raw == RawCompletion(
        text="partial answer",
        finish_reason="length",
        input_tokens=21,
        output_tokens=9,
    )


def test_sdk_message_conversion_preserves_roles_and_content() -> None:
    for role in ("system", "user", "assistant"):
        message = _to_sdk_message(LLMMessage(role=role, content="content"))
        assert message == {"role": role, "content": "content"}
