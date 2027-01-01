"""Configuration values for the RAG orchestration service."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from aksara.config import Settings
from aksara.generation.prompts import PROMPT_VERSION
from aksara.observability.cost import LlmPricing


def today_in_timezone(timezone_name: str) -> Callable[[], date]:
    """Return a date provider for the configured business timezone."""
    zone = ZoneInfo(timezone_name)

    def today() -> date:
        return datetime.now(zone).date()

    return today


def _require_positive(name: str, value: int | float) -> None:
    if value <= 0:
        raise ValueError(f"{name} must be positive")


@dataclass(frozen=True, slots=True)
class RagConfig:
    """RAG orchestration caps, budgets, and identifiers."""

    max_evidence_passages: int = 8
    max_context_tokens: int = 6000
    max_answer_tokens: int = 800
    retrieval_result_limit: int = 20
    prompt_version: str = PROMPT_VERSION
    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 2
    llm_retry_base_seconds: float = 0.25
    business_timezone: str = "Asia/Bangkok"
    fallback_model_id: str = "azure-openai/chat"
    llm_input_cost_per_million_usd: float = 0.0
    llm_output_cost_per_million_usd: float = 0.0

    def __post_init__(self) -> None:
        _require_positive("max_evidence_passages", self.max_evidence_passages)
        _require_positive("max_context_tokens", self.max_context_tokens)
        _require_positive("max_answer_tokens", self.max_answer_tokens)
        if not 1 <= self.retrieval_result_limit <= 100:
            raise ValueError("retrieval_result_limit must be between 1 and 100")
        if self.prompt_version != PROMPT_VERSION:
            raise ValueError(f"prompt_version must be {PROMPT_VERSION}")
        _require_positive("llm_timeout_seconds", self.llm_timeout_seconds)
        if self.llm_max_retries < 0:
            raise ValueError("llm_max_retries must not be negative")
        if self.llm_retry_base_seconds < 0:
            raise ValueError("llm_retry_base_seconds must not be negative")
        ZoneInfo(self.business_timezone)
        if not self.fallback_model_id.strip():
            raise ValueError("fallback_model_id must be non-empty")
        if self.llm_input_cost_per_million_usd < 0:
            raise ValueError("llm_input_cost_per_million_usd must be 0 or greater")
        if self.llm_output_cost_per_million_usd < 0:
            raise ValueError("llm_output_cost_per_million_usd must be 0 or greater")

    @property
    def llm_pricing(self) -> LlmPricing:
        """Return configured token pricing used for cost estimates."""
        return LlmPricing(
            input_cost_per_million_usd=self.llm_input_cost_per_million_usd,
            output_cost_per_million_usd=self.llm_output_cost_per_million_usd,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "RagConfig":
        """Build orchestration configuration from application settings."""
        return cls(
            max_evidence_passages=settings.max_evidence_passages,
            max_context_tokens=settings.max_context_tokens,
            max_answer_tokens=settings.max_answer_tokens,
            retrieval_result_limit=settings.retrieval_result_limit,
            prompt_version=settings.prompt_version,
            llm_timeout_seconds=settings.llm_timeout_seconds,
            llm_max_retries=settings.llm_max_retries,
            business_timezone=settings.business_timezone,
            fallback_model_id=f"azure-openai/{settings.azure_openai_chat_deployment}",
            llm_input_cost_per_million_usd=settings.llm_input_cost_per_million_usd,
            llm_output_cost_per_million_usd=settings.llm_output_cost_per_million_usd,
        )
