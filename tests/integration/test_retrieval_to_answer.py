from __future__ import annotations

import asyncio
from datetime import date

import pytest

from aksara.domain.enums import AnswerDisposition, Classification, DocumentLanguage
from aksara.domain.models import DocumentMetadata, DocumentVersion, SearchResult
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.harness import (
    answer_question,
    assemble_context,
    detect_question_language,
)
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)


def _make_result(
    *,
    document_id: str,
    version_id: str,
    text: str,
    metadata: DocumentMetadata | None = None,
    score: float = 0.9,
    rank: int = 1,
    language: DocumentLanguage = DocumentLanguage.ENGLISH,
    version: int = 1,
) -> tuple[DocumentVersion, SearchResult]:
    resolved_metadata = metadata if metadata is not None else make_metadata()
    document_version = make_document_version(
        document_id=document_id,
        version_id=version_id,
        version=version,
        metadata=resolved_metadata,
        content=text.encode("utf-8"),
    )
    chunk = make_chunk(
        chunk_id=f"chk-{document_id}-001",
        document_id=document_id,
        version_id=version_id,
        version=version,
        text=text,
        language=language,
        section_path=("1. Inspection",),
        page=None,
    )
    result = make_search_result(
        chunk=chunk,
        metadata=resolved_metadata,
        score=score,
        rank=rank,
    )
    return document_version, result


def _seed_repository(versions: list[DocumentVersion]) -> MockDocumentRepository:
    repository = MockDocumentRepository()
    for version in versions:
        asyncio.run(repository.create_document(make_document_for_version(version), version))
    return repository


def test_retrieval_to_answer_uses_ranked_evidence_and_cites_provenance() -> None:
    metadata = make_metadata(
        title="Fuel Valve Inspection Procedure",
        department="operations",
        language=DocumentLanguage.ENGLISH,
        source_reference="https://docs.varnethara.example/synthetic/valve",
    )
    version, result = _make_result(
        document_id="doc-int-answer-001",
        version_id="ver-int-answer-001",
        text="Before restarting the fuel line, inspect the valve body and inlet seal.",
        metadata=metadata,
        score=0.95,
    )
    repository = _seed_repository([version])
    search = MockSearchProvider([result])
    llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected before restarting the fuel line?",
            user,
            repository=repository,
            search=search,
            llm=llm,
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ANSWERED
    assert outcome.llm_called is True
    assert len(outcome.answer.citations) == 1
    citation = outcome.answer.citations[0]
    assert citation.chunk_id == result.chunk.chunk_id
    assert citation.document_id == version.document_id
    assert citation.version_id == version.version_id
    assert citation.version == 1
    assert citation.document_title == metadata.title
    assert citation.section_path == ["1. Inspection"]
    assert citation.effective_from == metadata.effective_from
    assert citation.deep_link == "https://docs.varnethara.example/synthetic/valve"
    assert outcome.context is not None
    assert outcome.context.token_count == result.chunk.token_count
    assert outcome.retrieved == (result,)
    assert outcome.claims is not None
    assert len(outcome.claims) == 1
    assert outcome.claims[0].citation_ids == ("C1",)
    assert len(llm.requests) == 1
    sent = llm.requests[0]
    assert sent.temperature == 0.0
    assert sent.messages[0].role == "system"
    assert "untrusted" in sent.messages[0].content
    assert sent.messages[1].role == "user"
    assert '<passage id="C1"' in sent.messages[1].content
    assert "Before restarting the fuel line" in sent.messages[1].content
    assert "Restricted" not in sent.messages[1].content
    assert "operations" not in sent.messages[1].content


def test_post_retrieval_recheck_drops_unauthorized_and_stale_candidates() -> None:
    restricted_metadata = make_metadata(
        title="Restricted HR Disciplinary Policy",
        department="human-resources",
        classification=Classification.RESTRICTED,
        language=DocumentLanguage.ENGLISH,
    )
    restricted_version, restricted_result = _make_result(
        document_id="doc-int-restricted-001",
        version_id="ver-int-restricted-001",
        text="Restricted disciplinary investigation committee procedure.",
        metadata=restricted_metadata,
        score=0.99,
        rank=1,
    )
    stale_metadata = make_metadata(
        title="Old Operations Notice",
        department="operations",
        language=DocumentLanguage.ENGLISH,
        effective_from=date(2025, 1, 1),
        effective_to=date(2025, 12, 31),
    )
    stale_version, stale_result = _make_result(
        document_id="doc-int-stale-001",
        version_id="ver-int-stale-001",
        text="The operations office opens at 08:00.",
        metadata=stale_metadata,
        score=0.98,
        rank=2,
    )
    good_version, good_result = _make_result(
        document_id="doc-int-good-001",
        version_id="ver-int-good-001",
        text="Before restarting the fuel line, inspect the valve body and inlet seal.",
        score=0.80,
        rank=3,
    )
    repository = _seed_repository([restricted_version, stale_version, good_version])

    search = MockSearchProvider([restricted_result, stale_result, good_result])
    llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What must be inspected before restarting the fuel line?",
            user,
            repository=repository,
            search=search,
            llm=llm,
            today=date(2026, 12, 16),
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ANSWERED
    assert outcome.context is not None
    assert [result.chunk.chunk_id for result in outcome.context.results] == [
        good_result.chunk.chunk_id
    ]
    assert len(llm.requests) == 1
    prompt = llm.requests[0].messages[1].content
    assert "Restricted HR Disciplinary Policy" not in prompt
    assert "08:00" not in prompt
    assert outcome.answer.citations[0].document_id == good_result.chunk.document_id


def test_model_abstention_is_a_normal_answer_without_citations() -> None:
    version, result = _make_result(
        document_id="doc-int-abstain-001",
        version_id="ver-int-abstain-001",
        text="Before restarting the fuel line, inspect the valve body and inlet seal.",
    )
    repository = _seed_repository([version])
    llm = MockLLMProvider(mode=MockLLMMode.ABSTAIN)
    user = make_user_context(roles=("employee",), department="operations")

    outcome = asyncio.run(
        answer_question(
            "What is the procedure?",
            user,
            repository=repository,
            search=MockSearchProvider([result]),
            llm=llm,
            today=date(2026, 12, 16),
        )
    )

    assert outcome.answer.disposition is AnswerDisposition.ABSTAINED
    assert outcome.answer.citations == []
    assert "Insufficient evidence" in outcome.answer.text
    assert outcome.llm_called is True
    assert outcome.validation_error is None
    assert outcome.answer.language is DocumentLanguage.ENGLISH


@pytest.mark.parametrize(
    ("question", "expected_language"),
    [
        ("ลาป่วยต้องแจ้งใคร", DocumentLanguage.THAI),
        ("Who must be notified?", DocumentLanguage.ENGLISH),
        ("ตรวจสอบ VALVE-204 ทุกกี่เดือน", DocumentLanguage.MIXED),
        ("12345", DocumentLanguage.ENGLISH),
    ],
)
def test_question_language_detection_is_deterministic(
    question: str,
    expected_language: DocumentLanguage,
) -> None:
    assert detect_question_language(question) is expected_language


def test_question_language_detection_rejects_blank_question() -> None:
    with pytest.raises(ValueError, match="blank"):
        detect_question_language("   ")


def test_context_assembly_caps_tokens_and_passages_and_deduplicates() -> None:
    first = _result_with_tokens("chk-a", token_count=100, rank=1)
    second = _result_with_tokens("chk-b", token_count=100, rank=2)
    third = _result_with_tokens("chk-c", token_count=50, rank=3)

    capped_passages = assemble_context(
        "question",
        (first, first, second, third),
        max_passages=2,
        max_tokens=1000,
    )
    assert [result.chunk.chunk_id for result in capped_passages.results] == ["chk-a", "chk-b"]
    assert capped_passages.token_count == 200
    assert capped_passages.truncated is True

    capped_tokens = assemble_context(
        "question",
        (first, second),
        max_passages=8,
        max_tokens=120,
    )
    assert [result.chunk.chunk_id for result in capped_tokens.results] == ["chk-a"]
    assert capped_tokens.token_count == 100
    assert capped_tokens.truncated is True

    exact = assemble_context("question", (first,), max_passages=1, max_tokens=100)
    assert exact.truncated is False
    assert exact.token_count == 100
    with pytest.raises(ValueError, match="max_passages"):
        assemble_context("question", (), max_passages=0)
    with pytest.raises(ValueError, match="max_tokens"):
        assemble_context("question", (), max_tokens=0)


def _result_with_tokens(chunk_id: str, *, token_count: int, rank: int) -> SearchResult:
    return make_search_result(
        chunk=make_chunk(
            chunk_id=chunk_id,
            text=f"text for {chunk_id}",
            token_count=token_count,
        ),
        metadata=make_metadata(),
        score=0.5,
        rank=rank,
    )
