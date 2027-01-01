import asyncio
import json

import pytest

from aksara.domain.enums import AnswerDisposition
from aksara.domain.errors import (
    DocumentRepositoryError,
    LLMProviderError,
    SearchProviderError,
)
from aksara.domain.models import DocumentVersion
from aksara.generation.config import RagConfig
from aksara.interfaces.llm import FinishReason, LLMRequest, LLMResponse
from tests.fakes.llm import MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.builders import make_search_result
from tests.support.rag import answer_question as _answer_question
from tests.support.rag import build_service, register_results
from tests.support.rag import setup_repository as _setup_repository


def _grounded_response() -> LLMResponse:
    return LLMResponse(
        text=json.dumps(
            {
                "disposition": "answered",
                "answer": "Inspect the valve [C1].",
                "claims": [{"claim": "Inspect the valve", "citation_ids": ["C1"]}],
                "abstention_message": "",
            }
        ),
        model_id="flaky-model",
        input_tokens=10,
        output_tokens=5,
        finish_reason=FinishReason.STOP,
    )


class _FlakyLLMProvider:
    def __init__(self, failures: int) -> None:
        self._failures = failures
        self.requests: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if len(self.requests) <= self._failures:
            raise LLMProviderError("synthetic outage")
        return _grounded_response()


class _SlowLLMProvider:
    def __init__(self, delay: float = 0.05) -> None:
        self._delay = delay
        self.calls = 0

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        await asyncio.sleep(self._delay)
        return _grounded_response()


class _NonStopLLMProvider:
    async def generate(self, request: LLMRequest) -> LLMResponse:
        return _grounded_response().model_copy(update={"finish_reason": FinishReason.LENGTH})


class _FailingCitationRepository(MockDocumentRepository):
    def __init__(self) -> None:
        super().__init__()
        self.fail_lookups = False

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        if self.fail_lookups:
            raise DocumentRepositoryError("synthetic citation-time repository outage")
        return await super().get_version(version_id)

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        if self.fail_lookups:
            raise DocumentRepositoryError("synthetic citation-time repository outage")
        return await super().get_latest_version(document_id)


class _ArmingLLMProvider:
    def __init__(self, repository: _FailingCitationRepository) -> None:
        self._repository = repository

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self._repository.fail_lookups = True
        return _grounded_response()


def test_incomplete_generation_is_withheld_as_abstention() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=_NonStopLLMProvider(),
    )

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.usage.reason_code == "incomplete_model_output"
    assert outcome.usage.input_tokens == 10
    assert outcome.usage.output_tokens == 5


def test_llm_failure_retries_then_succeeds() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    provider = _FlakyLLMProvider(failures=2)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
        config=RagConfig(
            llm_max_retries=2,
            llm_retry_base_seconds=0.0,
        ),
    )

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ANSWERED
    assert len(provider.requests) == 3


def test_llm_failure_exhausts_retry_budget_and_raises_typed_error() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    provider = _FlakyLLMProvider(failures=10)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
        config=RagConfig(
            llm_max_retries=2,
            llm_retry_base_seconds=0.0,
        ),
    )

    with pytest.raises(LLMProviderError) as error:
        _answer_question(service, "Question?")

    assert error.value.code == "llm_provider_unavailable"
    assert len(provider.requests) == 3


def test_llm_timeout_retries_then_raises_typed_error() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    provider = _SlowLLMProvider(delay=0.05)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
        config=RagConfig(
            llm_timeout_seconds=0.001,
            llm_max_retries=1,
            llm_retry_base_seconds=0.0,
        ),
    )

    with pytest.raises(LLMProviderError) as error:
        _answer_question(service, "Question?")

    assert error.value.code == "llm_provider_unavailable"
    assert provider.calls == 2


def test_citation_time_repository_failure_propagates_typed_error() -> None:
    results = (make_search_result(),)
    repository = _FailingCitationRepository()
    asyncio.run(register_results(repository, results))
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=_ArmingLLMProvider(repository),
    )

    with pytest.raises(DocumentRepositoryError) as error:
        _answer_question(service, "Question?")

    assert error.value.code == "repository_unavailable"


def test_search_and_repository_failures_propagate_typed_errors() -> None:
    search_error = SearchProviderError("synthetic search outage")
    search_service = build_service(
        search_provider=MockSearchProvider(fail_with=search_error),
        repository=MockDocumentRepository(),
        llm_provider=MockLLMProvider(),
    )
    with pytest.raises(SearchProviderError) as raised_search:
        _answer_question(search_service, "Question?")
    assert raised_search.value is search_error

    results = (make_search_result(),)
    repo_error = DocumentRepositoryError("synthetic repository outage")
    repo_service = build_service(
        search_provider=MockSearchProvider(results),
        repository=MockDocumentRepository(fail_with=repo_error),
        llm_provider=MockLLMProvider(),
    )
    with pytest.raises(DocumentRepositoryError) as raised_repo:
        _answer_question(repo_service, "Question?")
    assert raised_repo.value is repo_error
