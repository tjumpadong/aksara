"""Query state and outcome construction with usage logging."""

import logging
import time
from dataclasses import dataclass

from aksara.domain.enums import AnswerDisposition, DocumentLanguage
from aksara.domain.models import Answer, RetrievedContext, UserContext
from aksara.generation.abstention import QueryReason
from aksara.generation.usage import QueryUsage, RagOutcome

_LOGGER = logging.getLogger("aksara.generation")


@dataclass(frozen=True, slots=True)
class QueryState:
    request_id: str
    language: DocumentLanguage
    started: float
    context: RetrievedContext
    user_context: UserContext


def abstained_answer(
    *,
    text: str,
    language: DocumentLanguage,
    model_id: str,
    prompt_version: str,
) -> Answer:
    return Answer(
        text=text,
        disposition=AnswerDisposition.ABSTAINED,
        citations=[],
        language=language,
        model_id=model_id,
        prompt_version=prompt_version,
    )


def finish_outcome(
    *,
    answer: Answer,
    state: QueryState,
    reason: QueryReason | None,
    input_tokens: int,
    output_tokens: int,
) -> RagOutcome:
    duration_ms = round((time.perf_counter() - state.started) * 1000.0, 3)
    usage = QueryUsage(
        request_id=state.request_id,
        disposition=answer.disposition,
        reason_code=None if reason is None else reason.value,
        model_id=answer.model_id,
        prompt_version=answer.prompt_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        passage_count=len(state.context.results),
        context_tokens=state.context.token_count,
        truncated=state.context.truncated,
        degraded=state.context.degraded,
        duration_ms=duration_ms,
    )
    _LOGGER.info(
        "query.completed",
        extra={
            "event": "query.completed",
            "outcome": answer.disposition.value,
            "reason_code": usage.reason_code,
            "model_id": answer.model_id,
            "prompt_version": answer.prompt_version,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "passage_count": usage.passage_count,
            "context_tokens": usage.context_tokens,
            "truncated": usage.truncated,
            "degraded": usage.degraded,
            "duration_ms": usage.duration_ms,
        },
    )
    return RagOutcome(answer=answer, usage=usage)
