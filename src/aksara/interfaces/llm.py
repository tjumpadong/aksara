"""LLM provider interface and its request and result models."""

from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class FinishReason(StrEnum):
    """Normalized reason a generation call ended."""

    STOP = "stop"
    LENGTH = "length"
    CONTENT_FILTER = "content_filter"
    OTHER = "other"


class LLMMessage(BaseModel):
    """One role-tagged message in a generation request."""

    role: Literal["system", "user", "assistant"]
    content: str


class LLMRequest(BaseModel):
    """Text generation request passed to an LLM provider."""

    messages: list[LLMMessage] = Field(min_length=1)
    max_output_tokens: int = Field(gt=0)
    temperature: float = Field(ge=0.0)


class LLMResponse(BaseModel):
    """Generated text and usage metadata returned by an LLM provider."""

    text: str
    model_id: str = Field(min_length=1, max_length=200)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    finish_reason: FinishReason


class LLMProvider(Protocol):
    """Generate text from a role-tagged prompt without vendor SDK types in the contract."""

    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Return generated text and usage; provider failures raise a typed error."""
        ...
