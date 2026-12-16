from __future__ import annotations

import asyncio
from datetime import date

import pytest

from aksara.domain.enums import (
    AnswerDisposition,
    Classification,
    DocumentLanguage,
    DocumentStatus,
)
from aksara.domain.models import SearchResult
from tests.fakes.llm import MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.harness import NO_EVIDENCE_TEXT, answer_question
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)


def _restricted_result() -> tuple[MockDocumentRepository, SearchResult]:
    metadata = make_metadata(
        title="Restricted HR Policy",
        department="human-resources",
        classification=Classification.RESTRICTED,
    )
    version = make_document_version(
        document_id="doc-int-empty-001",
        version_id="ver-int-empty-001",
        metadata=metadata,
        content=b"Restricted content.",
    )
    repository = MockDocumentRepository()
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id="chk-doc-int-empty-001",
        document_id="doc-int-empty-001",
        version_id="ver-int-empty-001",
        text="Restricted content.",
        page=None,
    )
    result = make_search_result(chunk=chunk, metadata=metadata, score=0.9, rank=1)
    return repository, result


@pytest.mark.parametrize(
    ("question", "expected_language"),
    [
        ("What is the mobile application release process?", DocumentLanguage.ENGLISH),
        ("ขั้นตอนการปล่อยแอปพลิเคชันมือถือคืออะไร?", DocumentLanguage.THAI),
        ("ตรวจสอบ API release process อย่างไร?", DocumentLanguage.MIXED),
    ],
)
def test_empty_retrieval_abstains_without_calling_the_model(
    question: str,
    expected_language: DocumentLanguage,
) -> None:
    repository = MockDocumentRepository()
    llm = MockLLMProvider()
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            question,
            user,
            repository=repository,
            search=MockSearchProvider([]),
            llm=llm,
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.text == NO_EVIDENCE_TEXT
    assert outcome.answer.citations == []
    assert outcome.answer.language is expected_language
    assert outcome.llm_called is False
    assert llm.requests == []
    assert outcome.retrieved == ()
    assert outcome.context is not None
    assert outcome.context.results == []
    assert outcome.validation_error is None


def test_retrieval_dropped_by_post_retrieval_checks_abstains_without_model_call() -> None:
    repository, result = _restricted_result()
    llm = MockLLMProvider()
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What does the restricted policy say?",
            user,
            repository=repository,
            search=MockSearchProvider([result]),
            llm=llm,
            today=date(2026, 12, 16),
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.answer.text == NO_EVIDENCE_TEXT
    assert len(outcome.retrieved) == 1
    assert outcome.context is not None
    assert outcome.context.results == []
    assert outcome.llm_called is False
    assert llm.requests == []


def test_retrieval_dropped_as_superseded_abstains_without_model_call() -> None:
    repository, _restricted_result_model = _restricted_result()
    metadata = make_metadata(
        title="Internal Operations Policy",
        department="operations",
        classification=Classification.INTERNAL,
    )
    version = make_document_version(
        document_id="doc-int-empty-002",
        version_id="ver-int-empty-002",
        metadata=metadata,
        content=b"Internal content.",
    )
    asyncio.run(repository.create_document(make_document_for_version(version), version))
    chunk = make_chunk(
        chunk_id="chk-doc-int-empty-002",
        document_id="doc-int-empty-002",
        version_id="ver-int-empty-002",
        text="Internal content.",
        page=None,
    )
    active_result = make_search_result(
        chunk=chunk,
        metadata=metadata,
        score=0.9,
        rank=1,
    )
    asyncio.run(repository.update_version_status(version.version_id, DocumentStatus.SUPERSEDED))
    llm = MockLLMProvider()
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What does the operations policy say?",
            user,
            repository=repository,
            search=MockSearchProvider([active_result]),
            llm=llm,
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert outcome.llm_called is False
    assert outcome.context is not None
    assert outcome.context.results == []
