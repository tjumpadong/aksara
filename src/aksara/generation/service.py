"""Stateless RAG orchestration service for grounded question answering."""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import date
from secrets import SystemRandom

from opentelemetry import trace

from aksara.domain.errors import LLMProviderError
from aksara.domain.models import UserContext
from aksara.generation.authorization import is_document_authorized
from aksara.generation.config import RagConfig, today_in_timezone
from aksara.generation.context import assemble_context
from aksara.generation.evidence import Authorizer, EvidenceGuard
from aksara.generation.injection import detect_prompt_injection
from aksara.generation.interpreter import ResponseInterpreter
from aksara.generation.language import detect_question_language
from aksara.generation.outcomes import QueryState
from aksara.generation.prompts import build_llm_request
from aksara.generation.usage import RagOutcome
from aksara.interfaces.llm import LLMProvider, LLMRequest, LLMResponse
from aksara.interfaces.repository import DocumentRepository
from aksara.interfaces.search import SearchProvider, SearchQuery
from aksara.middleware import request_id_context

_LOGGER = logging.getLogger("aksara.generation")
_AUDIT_LOGGER = logging.getLogger("aksara.audit")
_TRACER = trace.get_tracer("aksara.generation")
_MAX_RETRY_DELAY_SECONDS = 2.0
_RANDOM = SystemRandom()


class RagService:
    """Coordinate retrieval, evidence checks, context assembly, generation, and citations."""

    def __init__(
        self,
        *,
        search_provider: SearchProvider,
        repository: DocumentRepository,
        llm_provider: LLMProvider,
        config: RagConfig | None = None,
        authorizer: Authorizer = is_document_authorized,
        today_provider: Callable[[], date] | None = None,
    ) -> None:
        self._search_provider = search_provider
        self._llm_provider = llm_provider
        self._config = config or RagConfig()
        self._today = today_provider or today_in_timezone(self._config.business_timezone)
        evidence_guard = EvidenceGuard(
            repository=repository,
            today_provider=self._today,
            authorizer=authorizer,
        )
        self._evidence_guard = evidence_guard
        self._interpreter = ResponseInterpreter(
            config=self._config,
            evidence_guard=evidence_guard,
        )

    async def answer_question(
        self,
        question: str,
        user_context: UserContext,
        *,
        request_id: str | None = None,
    ) -> RagOutcome:
        """Answer a validated question with citations or a safe abstention."""
        started = time.perf_counter()
        language = detect_question_language(question)
        resolved_request_id = request_id or request_id_context.get()

        with _TRACER.start_as_current_span(
            "rag.query", record_exception=False, set_status_on_exception=False
        ) as query_span:
            query_span.set_attribute("rag.prompt_version", self._config.prompt_version)
            query_span.set_attribute("rag.language", language.value)

            with _TRACER.start_as_current_span(
                "rag.retrieval", record_exception=False, set_status_on_exception=False
            ) as retrieval_span:
                candidates = await self._search_provider.search(
                    SearchQuery(
                        query=question,
                        user_context=user_context,
                        limit=self._config.retrieval_result_limit,
                    )
                )
                retrieval_span.set_attribute("retrieval.candidate_count", len(candidates))

            with _TRACER.start_as_current_span(
                "rag.post_retrieval_check",
                record_exception=False,
                set_status_on_exception=False,
            ) as post_retrieval_span:
                selection = await self._evidence_guard.filter_results(candidates, user_context)
                post_retrieval_span.set_attribute("post_retrieval.candidate_count", len(candidates))
                post_retrieval_span.set_attribute(
                    "post_retrieval.unauthorized_count", selection.unauthorized_count
                )
                post_retrieval_span.set_attribute(
                    "post_retrieval.outdated_count", selection.outdated_count
                )

            with _TRACER.start_as_current_span(
                "rag.context_assembly", record_exception=False, set_status_on_exception=False
            ) as context_span:
                context = assemble_context(
                    question,
                    selection.results,
                    max_passages=self._config.max_evidence_passages,
                    max_tokens=self._config.max_context_tokens,
                )
                context_span.set_attribute("context.passage_count", len(context.results))
                context_span.set_attribute("context.token_count", context.token_count)
                context_span.set_attribute("context.truncated", context.truncated)
                injection_signal = detect_prompt_injection(context)
                context_span.set_attribute(
                    "context.prompt_injection_suspected",
                    injection_signal.suspected,
                )
                query_span.set_attribute(
                    "rag.prompt_injection_suspected",
                    injection_signal.suspected,
                )
                if injection_signal.suspected:
                    _AUDIT_LOGGER.warning(
                        "audit.prompt_injection_detected",
                        extra={
                            "event": "audit.prompt_injection_detected",
                            "outcome": "security_signal",
                            "action": "context_assembly",
                            "principal_id": user_context.principal_id,
                            "reason_code": "prompt_injection_suspected",
                            "passage_count": injection_signal.matched_count,
                        },
                    )

            state = QueryState(
                request_id=resolved_request_id,
                language=language,
                started=started,
                context=context,
                user_context=user_context,
            )
            if not context.results:
                return self._interpreter.no_evidence(state)

            request = build_llm_request(context, max_output_tokens=self._config.max_answer_tokens)
            with _TRACER.start_as_current_span(
                "rag.generation", record_exception=False, set_status_on_exception=False
            ) as generation_span:
                response = await self._generate_with_retries(request)
                generation_span.set_attribute("generation.model_id", response.model_id)
                generation_span.set_attribute("generation.input_tokens", response.input_tokens)
                generation_span.set_attribute("generation.output_tokens", response.output_tokens)

            return await self._interpreter.interpret(response, state)

    async def _generate_with_retries(self, request: LLMRequest) -> LLMResponse:
        attempts = self._config.llm_max_retries + 1
        last_error: LLMProviderError | None = None
        for attempt in range(attempts):
            try:
                return await asyncio.wait_for(
                    self._llm_provider.generate(request),
                    timeout=self._config.llm_timeout_seconds,
                )
            except TimeoutError:
                last_error = LLMProviderError("LLM provider request timed out.")
                _LOGGER.warning(
                    "llm.timeout",
                    extra={
                        "event": "llm.timeout",
                        "error_code": last_error.code,
                        "attempt": attempt + 1,
                    },
                )
            except LLMProviderError as error:
                last_error = error
                _LOGGER.warning(
                    "llm.provider_error",
                    extra={
                        "event": "llm.provider_error",
                        "error_code": error.code,
                        "attempt": attempt + 1,
                    },
                )
            if attempt < attempts - 1:
                await self._sleep_before_retry(attempt)
        if last_error is None:
            raise LLMProviderError("LLM provider failed to produce a response.")
        raise last_error

    async def _sleep_before_retry(self, attempt: int) -> None:
        base = self._config.llm_retry_base_seconds
        if base == 0:
            return
        delay = min(base * (2**attempt), _MAX_RETRY_DELAY_SECONDS)
        await asyncio.sleep(_RANDOM.uniform(delay * 0.8, delay * 1.2))
