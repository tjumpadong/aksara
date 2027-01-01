"""Model response interpretation, citation validation, and abstention withholding."""

import logging
from typing import assert_never

from opentelemetry import trace

from aksara.domain.enums import AnswerDisposition
from aksara.domain.errors import CitationValidationError, UnknownCitationError
from aksara.domain.models import Answer
from aksara.generation.abstention import (
    QueryReason,
    insufficient_evidence_message,
    no_evidence_message,
    verification_failed_message,
)
from aksara.generation.citations import map_citations, supplied_labels
from aksara.generation.config import RagConfig
from aksara.generation.evidence import EvidenceGuard, EvidenceStatus
from aksara.generation.outcomes import QueryState, abstained_answer, finish_outcome
from aksara.generation.output import (
    ModelOutput,
    ModelOutputError,
    SensitiveOutputError,
    parse_model_output,
    validate_abstained_output,
    validate_answered_output,
)
from aksara.generation.usage import RagOutcome
from aksara.interfaces.llm import FinishReason, LLMResponse

_AUDIT_LOGGER = logging.getLogger("aksara.audit")
_TRACER = trace.get_tracer("aksara.generation")


class ResponseInterpreter:
    """Turn one LLM response into a validated answer or a safe abstention."""

    def __init__(
        self,
        *,
        config: RagConfig,
        evidence_guard: EvidenceGuard,
    ) -> None:
        self._config = config
        self._evidence_guard = evidence_guard

    def no_evidence(self, state: QueryState) -> RagOutcome:
        answer = self._abstained(
            no_evidence_message(state.language),
            state,
            self._config.fallback_model_id,
        )
        return finish_outcome(
            answer=answer,
            state=state,
            reason=QueryReason.NO_EVIDENCE,
            input_tokens=0,
            output_tokens=0,
        )

    async def interpret(self, response: LLMResponse, state: QueryState) -> RagOutcome:
        if response.finish_reason is not FinishReason.STOP:
            return self._withheld(
                state,
                reason=QueryReason.INCOMPLETE_MODEL_OUTPUT,
                model_id=response.model_id,
                response=response,
            )

        try:
            output = parse_model_output(response.text)
        except ModelOutputError:
            return self._withheld(
                state,
                reason=QueryReason.MALFORMED_MODEL_OUTPUT,
                model_id=response.model_id,
                response=response,
            )

        match output.disposition:
            case AnswerDisposition.ABSTAINED:
                try:
                    message = validate_abstained_output(
                        output,
                        fallback_message=insufficient_evidence_message(state.language),
                    )
                except SensitiveOutputError:
                    return self._withheld(
                        state,
                        reason=QueryReason.SENSITIVE_OUTPUT_WITHHELD,
                        model_id=response.model_id,
                        response=response,
                    )
                except ModelOutputError:
                    return self._withheld(
                        state,
                        reason=QueryReason.MALFORMED_MODEL_OUTPUT,
                        model_id=response.model_id,
                        response=response,
                    )
                return finish_outcome(
                    answer=self._abstained(message, state, response.model_id),
                    state=state,
                    reason=QueryReason.INSUFFICIENT_EVIDENCE,
                    input_tokens=response.input_tokens,
                    output_tokens=response.output_tokens,
                )
            case AnswerDisposition.ANSWERED:
                return await self._handle_answered(output, response, state)
            case unreachable:
                assert_never(unreachable)

    async def _handle_answered(
        self,
        output: ModelOutput,
        response: LLMResponse,
        state: QueryState,
    ) -> RagOutcome:
        try:
            validated = validate_answered_output(
                output,
                supplied=supplied_labels(len(state.context.results)),
            )
            citations = map_citations(validated.cited_labels, state.context.results)
            label_to_result = {
                f"C{index}": result for index, result in enumerate(state.context.results, start=1)
            }
            cited_results = [
                (citation.citation_id, label_to_result[citation.citation_id])
                for citation in citations
            ]
            with _TRACER.start_as_current_span(
                "rag.citation_validation",
                record_exception=False,
                set_status_on_exception=False,
            ) as citation_span:
                citation_span.set_attribute("citation.count", len(citations))
                status = await self._evidence_guard.check_citations(
                    cited_results,
                    state.user_context,
                )
                citation_span.set_attribute("citation.status", status.value)
        except UnknownCitationError:
            return self._withheld(
                state,
                reason=QueryReason.UNKNOWN_CITATION,
                model_id=response.model_id,
                response=response,
            )
        except SensitiveOutputError:
            return self._withheld(
                state,
                reason=QueryReason.SENSITIVE_OUTPUT_WITHHELD,
                model_id=response.model_id,
                response=response,
            )
        except CitationValidationError:
            return self._withheld(
                state,
                reason=QueryReason.CITATION_VALIDATION_FAILED,
                model_id=response.model_id,
                response=response,
            )
        except ModelOutputError:
            return self._withheld(
                state,
                reason=QueryReason.MALFORMED_MODEL_OUTPUT,
                model_id=response.model_id,
                response=response,
            )

        match status:
            case EvidenceStatus.ALLOWED:
                answer = Answer(
                    text=validated.text,
                    disposition=AnswerDisposition.ANSWERED,
                    citations=list(citations),
                    language=state.language,
                    model_id=response.model_id,
                    prompt_version=self._config.prompt_version,
                )
                return finish_outcome(
                    answer=answer,
                    state=state,
                    reason=None,
                    input_tokens=response.input_tokens,
                    output_tokens=response.output_tokens,
                )
            case EvidenceStatus.UNAUTHORIZED:
                return self._withheld(
                    state,
                    reason=QueryReason.UNAUTHORIZED_CITATION,
                    model_id=response.model_id,
                    response=response,
                )
            case EvidenceStatus.OUTDATED:
                return self._withheld(
                    state,
                    reason=QueryReason.OUTDATED_EVIDENCE,
                    model_id=response.model_id,
                    response=response,
                )
            case unreachable:
                assert_never(unreachable)

    def _withheld(
        self,
        state: QueryState,
        *,
        reason: QueryReason,
        model_id: str,
        response: LLMResponse,
    ) -> RagOutcome:
        _AUDIT_LOGGER.warning(
            "audit.answer_withheld",
            extra={
                "event": "audit.answer_withheld",
                "outcome": "withheld",
                "action": "answer_release",
                "principal_id": state.user_context.principal_id,
                "reason_code": reason.value,
            },
        )
        return finish_outcome(
            answer=self._abstained(
                verification_failed_message(state.language),
                state,
                model_id,
            ),
            state=state,
            reason=reason,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
        )

    def _abstained(self, text: str, state: QueryState, model_id: str) -> Answer:
        return abstained_answer(
            text=text,
            language=state.language,
            model_id=model_id,
            prompt_version=self._config.prompt_version,
        )
