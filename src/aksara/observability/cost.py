"""LLM pricing configuration and estimated cost calculation."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LlmPricing:
    """Per-million-token rates used to estimate generation cost in USD."""

    input_cost_per_million_usd: float = 0.0
    output_cost_per_million_usd: float = 0.0

    def __post_init__(self) -> None:
        if self.input_cost_per_million_usd < 0:
            raise ValueError("llm input cost per million tokens must be 0 or greater")
        if self.output_cost_per_million_usd < 0:
            raise ValueError("llm output cost per million tokens must be 0 or greater")

    @property
    def configured(self) -> bool:
        """Return whether any rate is configured for cost estimation."""
        return self.input_cost_per_million_usd > 0 or self.output_cost_per_million_usd > 0

    def estimate_usd(self, *, input_tokens: int, output_tokens: int) -> float | None:
        """Estimate USD cost from token usage, or None when pricing is unconfigured."""
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("token counts must not be negative")
        if not self.configured:
            return None
        cost = (
            input_tokens * self.input_cost_per_million_usd
            + output_tokens * self.output_cost_per_million_usd
        ) / 1_000_000
        return round(cost, 8)
