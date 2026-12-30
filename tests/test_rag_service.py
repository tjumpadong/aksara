import asyncio
import json
import logging
from datetime import date

import pytest

from aksara.domain.enums import (
    AnswerDisposition,
    Classification,
    DocumentLanguage,
    DocumentStatus,
)
from aksara.domain.models import DocumentMetadata, SearchResult, UserContext
from aksara.generation.abstention import no_evidence_message
from aksara.generation.config import RagConfig
from aksara.interfaces.llm import LLMRequest, LLMResponse
from aksara.middleware import request_id_context
from aksara.telemetry import JsonLogFormatter
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.builders import (
    make_chunk,
    make_document_version,
    make_metadata,
    make_search_result,
)
from tests.support.rag import answer_question as _answer_question
from tests.support.rag import build_service
from tests.support.rag import setup_repository as _setup_repository


def _custom_result(
    *,
    chunk_id: str,
    document_id: str,
    version_id: str,
    metadata: DocumentMetadata,
    rank: int,
    text: str,
) -> SearchResult:
    chunk = make_chunk(
        chunk_id=chunk_id,
        document_id=document_id,
        version_id=version_id,
        text=text,
        section_path=["Procedures"],
        page=None,
    )
    return make_search_result(
        chunk=chunk,
        metadata=metadata,
        score=1.0,
        rank=rank,
    )


class _StatusChangingLLMProvider:
    def __init__(
        self,
        *,
        repository: MockDocumentRepository,
        version_id: str,
        inner: MockLLMProvider,
    ) -> None:
        self._repository = repository
        self._version_id = version_id
        self._inner = inner

    async def generate(self, request: LLMRequest) -> LLMResponse:
        await self._repository.update_version_status(
            self._version_id,
            DocumentStatus.SUPERSEDED,
        )
        return await self._inner.generate(request)


class _FlipAuthorizer:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, user_context: UserContext, metadata: DocumentMetadata) -> bool:
        self.calls += 1
        return self.calls == 1


def test_grounded_answer_returns_citations_usage_and_sanitized_logs(
    sample_results: tuple[SearchResult, ...],
    caplog: pytest.LogCaptureFixture,
) -> None:
    repository = _setup_repository(sample_results)
    provider = MockLLMProvider()
    service = build_service(
        search_provider=MockSearchProvider(sample_results),
        repository=repository,
        llm_provider=provider,
        config=RagConfig(max_answer_tokens=333, llm_retry_base_seconds=0.0),
    )
    caplog.set_level(logging.INFO, logger="aksara.generation")
    question = "CANARY-QUESTION What should be inspected?"

    token = request_id_context.set("req-rag-1")
    try:
        outcome = _answer_question(service, question, request_id="req-rag-1")
        formatted = "\n".join(JsonLogFormatter().format(record) for record in caplog.records)
    finally:
        request_id_context.reset(token)

    answer = outcome.answer
    assert answer.disposition is AnswerDisposition.ANSWERED
    assert answer.text == "Grounded response based on the provided evidence [C1]."
    assert answer.language is DocumentLanguage.ENGLISH
    assert answer.model_id == "fake-chat-v1"
    assert answer.prompt_version == "rag-v1"
    assert len(answer.citations) == 1
    assert answer.citations[0].chunk_id == sample_results[0].chunk.chunk_id
    assert answer.citations[0].document_id == sample_results[0].chunk.document_id

    assert len(provider.requests) == 1
    request = provider.requests[0]
    assert request.temperature == 0.0
    assert request.max_output_tokens == 333
    assert [message.role for message in request.messages] == ["system", "user"]
    assert "CANARY-QUESTION" in request.messages[1].content
    assert sample_results[0].chunk.chunk_id not in request.messages[1].content

    usage = outcome.usage
    assert usage.request_id == "req-rag-1"
    assert usage.disposition is AnswerDisposition.ANSWERED
    assert usage.reason_code is None
    assert usage.input_tokens > 0
    assert usage.output_tokens > 0
    assert usage.passage_count == 3
    assert usage.context_tokens == sum(result.chunk.token_count for result in sample_results)
    assert usage.truncated is False
    assert usage.model_id == "fake-chat-v1"
    assert usage.prompt_version == "rag-v1"

    assert "CANARY-QUESTION" not in formatted
    assert sample_results[0].chunk.text not in formatted
    assert sample_results[0].document_metadata.title not in formatted
    parsed = [json.loads(line) for line in formatted.splitlines()]
    completed = [item for item in parsed if item["message"] == "query.completed"]
    assert completed[-1]["input_tokens"] == usage.input_tokens
    assert completed[-1]["output_tokens"] == usage.output_tokens
    assert completed[-1]["request_id"] == "req-rag-1"


def test_no_evidence_abstains_without_llm_call() -> None:
    provider = MockLLMProvider()
    service = build_service(
        search_provider=MockSearchProvider(),
        repository=MockDocumentRepository(),
        llm_provider=provider,
    )
    question = "ขั้นตอนการตรวจสอบวาล์วคืออะไร"

    outcome = _answer_question(service, question)

    answer = outcome.answer
    assert answer.disposition is AnswerDisposition.ABSTAINED
    assert answer.citations == []
    assert answer.language is DocumentLanguage.THAI
    assert answer.text == no_evidence_message(DocumentLanguage.THAI)
    assert answer.model_id == "azure-openai/chat"
    assert answer.prompt_version == "rag-v1"
    assert provider.requests == []
    assert outcome.usage.reason_code == "no_evidence"
    assert outcome.usage.input_tokens == 0
    assert outcome.usage.output_tokens == 0
    assert outcome.usage.passage_count == 0


def test_post_retrieval_recheck_drops_unauthorized_inactive_expired_and_stale_evidence(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ok = _custom_result(
        chunk_id="chunk-ok",
        document_id="doc-ok",
        version_id="ver-ok",
        metadata=make_metadata(title="Active policy"),
        rank=1,
        text="Authorized active procedure text.",
    )
    unauthorized = _custom_result(
        chunk_id="chunk-unauthorized",
        document_id="doc-unauthorized",
        version_id="ver-unauthorized",
        metadata=make_metadata(
            title="Confidential finance policy",
            department="finance",
            classification=Classification.CONFIDENTIAL,
        ),
        rank=2,
        text="Unauthorized confidential text.",
    )
    inactive = _custom_result(
        chunk_id="chunk-inactive",
        document_id="doc-inactive",
        version_id="ver-inactive",
        metadata=make_metadata(title="Inactive policy"),
        rank=3,
        text="Inactive policy text.",
    )
    expired = _custom_result(
        chunk_id="chunk-expired",
        document_id="doc-expired",
        version_id="ver-expired",
        metadata=make_metadata(
            title="Expired policy",
            effective_from=date(2025, 1, 1),
            effective_to=date(2026, 6, 1),
        ),
        rank=4,
        text="Expired policy text.",
    )
    future = _custom_result(
        chunk_id="chunk-future",
        document_id="doc-future",
        version_id="ver-future",
        metadata=make_metadata(
            title="Future policy",
            effective_from=date(2027, 1, 1),
        ),
        rank=5,
        text="Future policy text.",
    )
    stale = _custom_result(
        chunk_id="chunk-stale",
        document_id="doc-stale",
        version_id="ver-stale-v1",
        metadata=make_metadata(title="Stale policy"),
        rank=6,
        text="Stale version text.",
    )
    missing = _custom_result(
        chunk_id="chunk-missing",
        document_id="doc-missing",
        version_id="ver-missing",
        metadata=make_metadata(title="Missing policy"),
        rank=7,
        text="Missing policy text.",
    )
    results = (ok, unauthorized, inactive, expired, future, stale, missing)
    repository = _setup_repository(results[:-1])
    asyncio.run(repository.update_version_status("ver-inactive", DocumentStatus.SUPERSEDED))
    newer_version = make_document_version(
        version_id="ver-stale-v2",
        document_id="doc-stale",
        version=2,
        status=DocumentStatus.ACTIVE,
        metadata=make_metadata(title="Current policy"),
    )
    asyncio.run(repository.create_version(newer_version))
    provider = MockLLMProvider()
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
    )
    caplog.set_level(logging.WARNING, logger="aksara.audit")

    outcome = _answer_question(service, "What is the authorized procedure?")

    assert outcome.answer.disposition is AnswerDisposition.ANSWERED
    assert len(outcome.answer.citations) == 1
    assert outcome.answer.citations[0].chunk_id == "chunk-ok"
    assert outcome.usage.passage_count == 1
    prompt = provider.requests[0].messages[1].content
    assert "Authorized active procedure text." in prompt
    for dropped_text in (
        "Unauthorized confidential text.",
        "Inactive policy text.",
        "Expired policy text.",
        "Future policy text.",
        "Stale version text.",
        "Missing policy text.",
    ):
        assert dropped_text not in prompt
    denied = [
        record for record in caplog.records if record.getMessage() == "audit.authorization_denied"
    ]
    assert len(denied) == 1
    assert vars(denied[0]).get("reason_code") == "unauthorized_citation"


def test_context_caps_truncate_and_all_over_budget_abstains_without_llm(
    sample_results: tuple[SearchResult, ...],
) -> None:
    repository = _setup_repository(sample_results)
    provider = MockLLMProvider()
    capped_service = build_service(
        search_provider=MockSearchProvider(sample_results),
        repository=repository,
        llm_provider=provider,
        config=RagConfig(max_evidence_passages=1, llm_retry_base_seconds=0.0),
    )
    capped = _answer_question(capped_service, "What should be inspected?")
    assert capped.answer.disposition is AnswerDisposition.ANSWERED
    assert capped.usage.passage_count == 1
    assert capped.usage.truncated is True
    assert len(capped.answer.citations) == 1

    provider.requests.clear()
    tiny_service = build_service(
        search_provider=MockSearchProvider(sample_results),
        repository=repository,
        llm_provider=provider,
        config=RagConfig(max_context_tokens=1, llm_retry_base_seconds=0.0),
    )
    tiny = _answer_question(tiny_service, "What should be inspected?")
    assert tiny.answer.disposition is AnswerDisposition.ABSTAINED
    assert tiny.answer.citations == []
    assert tiny.usage.reason_code == "no_evidence"
    assert tiny.usage.truncated is True
    assert provider.requests == []


def test_model_abstention_returns_abstained_answer_without_citations() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    provider = MockLLMProvider(mode=MockLLMMode.ABSTAIN)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
    )

    outcome = _answer_question(service, "What is not covered?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.answer.text == "Insufficient evidence to answer this question."
    assert outcome.answer.model_id == "fake-chat-v1"
    assert outcome.usage.reason_code == "insufficient_evidence"
    assert outcome.usage.input_tokens > 0
    assert outcome.usage.output_tokens > 0


def test_model_abstention_with_empty_message_uses_safe_fallback() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    response_text = json.dumps(
        {
            "disposition": "abstained",
            "answer": "",
            "claims": [],
            "abstention_message": "",
        }
    )
    provider = MockLLMProvider(response_text=response_text)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
    )

    outcome = _answer_question(service, "Is this covered?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.text == (
        "The available evidence is insufficient to answer that question."
    )
    assert outcome.answer.citations == []
    assert outcome.usage.reason_code == "insufficient_evidence"


@pytest.mark.parametrize(
    ("response_text", "expected_reason"),
    [
        ("not structured json", "malformed_model_output"),
        (
            json.dumps(
                {
                    "disposition": "answered",
                    "answer": "Unsupported [C404].",
                    "claims": [{"claim": "Unsupported", "citation_ids": ["C1"]}],
                    "abstention_message": "",
                }
            ),
            "unknown_citation",
        ),
        (
            json.dumps(
                {
                    "disposition": "answered",
                    "answer": "No citations in claims [C1].",
                    "claims": [],
                    "abstention_message": "",
                }
            ),
            "citation_validation_failed",
        ),
    ],
)
def test_invalid_model_output_is_withheld_without_exposing_raw_text(
    response_text: str,
    expected_reason: str,
) -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    provider = MockLLMProvider(response_text=response_text)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
    )

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert "not structured json" not in outcome.answer.text
    assert "C404" not in outcome.answer.text
    assert outcome.usage.reason_code == expected_reason
    assert outcome.usage.input_tokens > 0
    assert outcome.usage.output_tokens > 0


def test_uncited_model_output_is_withheld() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    provider = MockLLMProvider(mode=MockLLMMode.UNCITED)
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
    )

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.usage.reason_code == "citation_validation_failed"


def test_citation_time_state_change_withholds_answer_as_outdated() -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    inner = MockLLMProvider()
    provider = _StatusChangingLLMProvider(
        repository=repository,
        version_id=results[0].chunk.version_id,
        inner=inner,
    )
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
    )

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.usage.reason_code == "outdated_evidence"
    assert outcome.answer.text != "Grounded response based on the provided evidence [C1]."


def test_citation_time_authorization_failure_withholds_and_audits(
    caplog: pytest.LogCaptureFixture,
) -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    authorizer = _FlipAuthorizer()
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=MockLLMProvider(),
        authorizer=authorizer,
    )
    caplog.set_level(logging.WARNING, logger="aksara.audit")

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.usage.reason_code == "unauthorized_citation"
    withheld = [
        record for record in caplog.records if record.getMessage() == "audit.citation_withheld"
    ]
    assert len(withheld) == 1
    assert vars(withheld[0]).get("reason_code") == "unauthorized_citation"


def test_citation_time_unauthorized_and_superseded_withholds_as_unauthorized(
    caplog: pytest.LogCaptureFixture,
) -> None:
    results = (make_search_result(),)
    repository = _setup_repository(results)
    inner = MockLLMProvider()
    provider = _StatusChangingLLMProvider(
        repository=repository,
        version_id=results[0].chunk.version_id,
        inner=inner,
    )
    authorizer = _FlipAuthorizer()
    service = build_service(
        search_provider=MockSearchProvider(results),
        repository=repository,
        llm_provider=provider,
        authorizer=authorizer,
    )
    caplog.set_level(logging.WARNING, logger="aksara.audit")

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.usage.reason_code == "unauthorized_citation"
    withheld = [
        record for record in caplog.records if record.getMessage() == "audit.citation_withheld"
    ]
    assert len(withheld) == 1
    assert vars(withheld[0]).get("reason_code") == "unauthorized_citation"


def test_post_retrieval_unauthorized_and_superseded_is_audited_as_unauthorized(
    caplog: pytest.LogCaptureFixture,
) -> None:
    result = _custom_result(
        chunk_id="chunk-confidential",
        document_id="doc-confidential",
        version_id="ver-confidential",
        metadata=make_metadata(
            title="Confidential finance policy",
            department="finance",
            classification=Classification.CONFIDENTIAL,
        ),
        rank=1,
        text="Unauthorized confidential text.",
    )
    repository = _setup_repository((result,))
    asyncio.run(repository.update_version_status("ver-confidential", DocumentStatus.SUPERSEDED))
    provider = MockLLMProvider()
    service = build_service(
        search_provider=MockSearchProvider((result,)),
        repository=repository,
        llm_provider=provider,
    )
    caplog.set_level(logging.WARNING, logger="aksara.audit")

    outcome = _answer_question(service, "What is the policy?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.usage.reason_code == "no_evidence"
    assert provider.requests == []
    denied = [
        record for record in caplog.records if record.getMessage() == "audit.authorization_denied"
    ]
    assert len(denied) == 1
    assert vars(denied[0]).get("reason_code") == "unauthorized_citation"


def test_retrieved_answer_with_newer_version_is_not_included(
    sample_results: tuple[SearchResult, ...],
) -> None:
    repository = _setup_repository(sample_results[:1])
    newer = make_document_version(
        version_id="ver-newer",
        document_id=sample_results[0].chunk.document_id,
        version=2,
        metadata=sample_results[0].document_metadata,
    )
    asyncio.run(repository.create_version(newer))
    service = build_service(
        search_provider=MockSearchProvider(sample_results[:1]),
        repository=repository,
        llm_provider=MockLLMProvider(),
    )

    outcome = _answer_question(service, "Question?")

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.usage.reason_code == "no_evidence"
