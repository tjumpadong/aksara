from __future__ import annotations

import asyncio
import json
from datetime import date, datetime

from aksara.domain.enums import (
    AnswerDisposition,
    Classification,
    DocumentLanguage,
    DocumentStatus,
)
from aksara.domain.models import (
    Document,
    DocumentMetadata,
    DocumentVersion,
    SearchResult,
    VersionFailure,
)
from aksara.interfaces.llm import FinishReason, LLMRequest, LLMResponse
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.harness import WITHHELD_TEXT, answer_question
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)


def _active_result(
    *,
    document_id: str,
    version_id: str,
    text: str = "Before restarting the fuel line, inspect the valve body and inlet seal.",
    metadata: DocumentMetadata | None = None,
    score: float = 0.9,
    rank: int = 1,
) -> tuple[DocumentVersion, SearchResult]:
    resolved_metadata = metadata if metadata is not None else make_metadata()
    version = make_document_version(
        document_id=document_id,
        version_id=version_id,
        metadata=resolved_metadata,
        content=text.encode("utf-8"),
    )
    chunk = make_chunk(
        chunk_id=f"chk-{document_id}-001",
        document_id=document_id,
        version_id=version_id,
        text=text,
        section_path=("1. Inspection",),
        page=None,
    )
    return version, make_search_result(
        chunk=chunk,
        metadata=resolved_metadata,
        score=score,
        rank=rank,
    )


def _seed(versions: list[DocumentVersion]) -> MockDocumentRepository:
    repository = MockDocumentRepository()
    for version in versions:
        asyncio.run(repository.create_document(make_document_for_version(version), version))
    return repository


def _response_json(
    *,
    answer: str,
    claims: list[dict[str, object]],
    disposition: str = "answered",
    abstention_message: str = "",
) -> str:
    return json.dumps(
        {
            "disposition": disposition,
            "answer": answer,
            "claims": claims,
            "abstention_message": abstention_message,
        }
    )


class _StatusChangingLLM:
    def __init__(
        self,
        *,
        repository: MockDocumentRepository,
        version_id: str,
        new_status: DocumentStatus,
        response_text: str | None = None,
    ) -> None:
        self._repository = repository
        self._version_id = version_id
        self._new_status = new_status
        self._response_text = response_text
        self.requests: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        await self._repository.update_version_status(self._version_id, self._new_status)
        text = self._response_text or _response_json(
            answer="Inspect the valve body [C1].",
            claims=[{"claim": "Inspect the valve body", "citation_ids": ["C1"]}],
        )
        return LLMResponse(
            text=text,
            model_id="fake-chat-v1",
            input_tokens=10,
            output_tokens=10,
            finish_reason=FinishReason.STOP,
        )


class _MetadataChangingRepository:
    def __init__(
        self,
        inner: MockDocumentRepository,
        *,
        version_id: str,
        next_metadata: DocumentMetadata,
    ) -> None:
        self._inner = inner
        self._version_id = version_id
        self._next_metadata = next_metadata
        self._version_reads = 0

    async def create_document(self, document: Document, version: DocumentVersion) -> None:
        await self._inner.create_document(document, version)

    async def get_document(self, document_id: str) -> Document | None:
        return await self._inner.get_document(document_id)

    async def create_version(self, version: DocumentVersion) -> None:
        await self._inner.create_version(version)

    async def get_version(self, version_id: str) -> DocumentVersion | None:
        version = await self._inner.get_version(version_id)
        if version is None or version_id != self._version_id:
            return version
        self._version_reads += 1
        if self._version_reads >= 2:
            return version.model_copy(update={"metadata": self._next_metadata})
        return version

    async def get_latest_version(self, document_id: str) -> DocumentVersion | None:
        return await self._inner.get_latest_version(document_id)

    async def update_version_status(
        self,
        version_id: str,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> None:
        await self._inner.update_version_status(
            version_id,
            status,
            indexed_at=indexed_at,
            failure=failure,
        )


def test_unknown_citation_label_withholds_answer_and_returns_no_citations() -> None:
    version, result = _active_result(
        document_id="doc-int-cite-001",
        version_id="ver-int-cite-001",
    )
    repository = _seed([version])
    response = _response_json(
        answer="Unsupported claim [C404].",
        claims=[{"claim": "Unsupported claim", "citation_ids": ["C404"]}],
    )
    llm = MockLLMProvider(response_text=response)
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected?",
            user,
            repository=repository,
            search=MockSearchProvider([result]),
            llm=llm,
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.answer.text == WITHHELD_TEXT
    assert outcome.validation_error == "unknown_citation"
    assert outcome.llm_called is True
    assert "C404" not in outcome.answer.text


def test_claim_referencing_label_not_in_context_is_withheld() -> None:
    version, result = _active_result(
        document_id="doc-int-cite-002",
        version_id="ver-int-cite-002",
    )
    repository = _seed([version])
    response = _response_json(
        answer="Second passage claim [C2].",
        claims=[{"claim": "Second passage claim", "citation_ids": ["C2"]}],
    )
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected?",
            user,
            repository=repository,
            search=MockSearchProvider([result]),
            llm=MockLLMProvider(response_text=response),
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.validation_error == "unknown_citation"


def test_uncited_model_output_is_withheld_without_leaking_raw_text() -> None:
    version, result = _active_result(
        document_id="doc-int-cite-003",
        version_id="ver-int-cite-003",
    )
    repository = _seed([version])
    llm = MockLLMProvider(mode=MockLLMMode.UNCITED)
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected?",
            user,
            repository=repository,
            search=MockSearchProvider([result]),
            llm=llm,
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.answer.text == WITHHELD_TEXT
    assert outcome.validation_error == "model_output_invalid"
    assert "without supporting citations" not in outcome.answer.text


def test_malformed_and_extra_field_model_output_is_withheld() -> None:
    version, result = _active_result(
        document_id="doc-int-cite-004",
        version_id="ver-int-cite-004",
    )
    repository = _seed([version])
    user = make_user_context(roles=("employee",), department="operations")
    malformed_payloads = [
        "Not JSON at all.",
        json.dumps(
            {
                "disposition": "answered",
                "answer": "Answer [C1].",
                "claims": [{"claim": "Answer", "citation_ids": ["C1"]}],
                "abstention_message": "",
                "extra": "unexpected",
            }
        ),
        json.dumps(
            {
                "disposition": "answered",
                "answer": "Answer [C1].",
                "claims": [{"claim": "Answer", "citation_ids": []}],
                "abstention_message": "",
            }
        ),
    ]
    for payload in malformed_payloads:
        outcome = asyncio.run(
            answer_question(
                "What must be inspected?",
                user,
                repository=repository,
                search=MockSearchProvider([result]),
                llm=MockLLMProvider(response_text=payload),
            )
        )
        assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
        assert outcome.answer.citations == []
        assert outcome.answer.text == WITHHELD_TEXT
        assert outcome.validation_error == "model_output_invalid"


def test_citation_state_recheck_withholds_when_version_changes_during_generation() -> None:
    version, result = _active_result(
        document_id="doc-int-cite-005",
        version_id="ver-int-cite-005",
    )
    repository = _seed([version])
    llm = _StatusChangingLLM(
        repository=repository,
        version_id=version.version_id,
        new_status=DocumentStatus.SUPERSEDED,
    )
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected?",
            user,
            repository=repository,
            search=MockSearchProvider([result]),
            llm=llm,
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.validation_error == "outdated_evidence"
    assert outcome.llm_called is True


def test_citation_recheck_withholds_when_authorization_is_revoked() -> None:
    version, result = _active_result(
        document_id="doc-int-cite-006",
        version_id="ver-int-cite-006",
    )
    inner_repository = _seed([version])
    restricted_metadata = make_metadata(
        title="Restricted Policy",
        department="human-resources",
        classification=Classification.RESTRICTED,
        language=DocumentLanguage.ENGLISH,
    )
    repository = _MetadataChangingRepository(
        inner_repository,
        version_id=version.version_id,
        next_metadata=restricted_metadata,
    )
    llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected?",
            user,
            repository=repository,
            search=MockSearchProvider([result]),
            llm=llm,
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.validation_error == "unauthorized_citation"


def test_valid_multi_citation_answer_deduplicates_and_orders_labels() -> None:
    first_metadata = make_metadata(
        title="First Policy",
        source_reference="synthetic-first",
    )
    second_metadata = make_metadata(
        title="Second Policy",
        source_reference="https://docs.varnethara.example/synthetic/second",
    )
    first_version, first_result = _active_result(
        document_id="doc-int-cite-101",
        version_id="ver-int-cite-101",
        metadata=first_metadata,
        score=0.9,
        rank=1,
    )
    second_version, second_result = _active_result(
        document_id="doc-int-cite-102",
        version_id="ver-int-cite-102",
        metadata=second_metadata,
        score=0.8,
        rank=2,
    )
    repository = _seed([first_version, second_version])
    response = _response_json(
        answer="First claim [C1] and second claim [C2] restated [C1].",
        claims=[
            {"claim": "First claim", "citation_ids": ["C2", "C1"]},
            {"claim": "Second claim", "citation_ids": ["C1"]},
        ],
    )
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected?",
            user,
            repository=repository,
            search=MockSearchProvider([first_result, second_result]),
            llm=MockLLMProvider(response_text=response),
            today=date(2026, 12, 16),
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ANSWERED
    assert [citation.citation_id for citation in outcome.answer.citations] == ["C1", "C2"]
    assert outcome.answer.citations[0].document_id == first_result.chunk.document_id
    assert outcome.answer.citations[1].document_id == second_result.chunk.document_id
    assert outcome.answer.citations[0].deep_link is None
    assert (
        outcome.answer.citations[1].deep_link == "https://docs.varnethara.example/synthetic/second"
    )
