"""Request and token usage records for completed query outcomes."""

from dataclasses import dataclass

from aksara.domain.enums import AnswerDisposition
from aksara.domain.models import Answer


@dataclass(frozen=True, slots=True)
class QueryUsage:
    """Server-side usage record for one query request."""

    request_id: str
    disposition: AnswerDisposition
    reason_code: str | None
    model_id: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    passage_count: int
    context_tokens: int
    truncated: bool
    degraded: bool
    duration_ms: float
    estimated_cost_usd: float | None = None


@dataclass(frozen=True, slots=True)
class RagOutcome:
    """Final answer and internal usage record returned by RAG orchestration."""

    answer: Answer
    usage: QueryUsage
