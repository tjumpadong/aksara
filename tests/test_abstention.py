import pytest

from aksara.domain.enums import AnswerDisposition, DocumentLanguage
from aksara.domain.models import Answer, SearchResult
from tests.support.builders import SearchResultBuilder, make_search_result
from tests.support.models import SearchCaseFixture
from tests.support.reference import (
    AbstentionReason,
    EvidenceDecision,
    assess_evidence,
    map_citations,
)


def test_assess_evidence_abstains_with_no_evidence() -> None:
    decision = assess_evidence((), min_score=0.5)

    assert decision.selected == ()
    assert decision.abstention_reason is AbstentionReason.NO_EVIDENCE


def test_assess_evidence_marks_below_threshold_evidence_insufficient(
    sample_results: tuple[SearchResult, ...],
) -> None:
    weak_results = tuple(
        SearchResultBuilder(result).with_score(0.2).build() for result in sample_results
    )

    decision = assess_evidence(weak_results, min_score=0.6)

    assert decision.selected == ()
    assert decision.abstention_reason is AbstentionReason.INSUFFICIENT_EVIDENCE


def test_assess_evidence_selects_sufficient_evidence_in_order_with_limit(
    sample_results: tuple[SearchResult, ...],
) -> None:
    decision = assess_evidence(sample_results, min_score=0.5, max_items=2)

    assert decision.abstention_reason is None
    assert [result.chunk.chunk_id for result in decision.selected] == [
        "chunk-th-policy-001",
        "chunk-mixed-procedure-001",
    ]
    assert decision.selected[0].score >= decision.selected[1].score


def test_assess_evidence_threshold_is_inclusive() -> None:
    boundary = make_search_result(score=0.7)

    decision = assess_evidence((boundary,), min_score=0.7)

    assert decision.selected == (boundary,)
    assert decision.abstention_reason is None


def test_missing_evidence_fixture_abstains_with_no_evidence(
    missing_evidence_case: SearchCaseFixture,
) -> None:
    decision = assess_evidence(
        missing_evidence_case.results,
        min_score=missing_evidence_case.relevance_threshold,
    )

    assert missing_evidence_case.results == ()
    assert decision.abstention_reason is AbstentionReason.NO_EVIDENCE


def test_insufficient_evidence_fixture_abstains_as_insufficient(
    insufficient_evidence_case: SearchCaseFixture,
) -> None:
    decision = assess_evidence(
        insufficient_evidence_case.results,
        min_score=insufficient_evidence_case.relevance_threshold,
    )

    assert len(insufficient_evidence_case.results) == 1
    assert decision.selected == ()
    assert decision.abstention_reason is AbstentionReason.INSUFFICIENT_EVIDENCE


@pytest.mark.parametrize("min_score", [float("nan"), float("inf"), float("-inf")])
def test_assess_evidence_rejects_non_finite_thresholds(min_score: float) -> None:
    with pytest.raises(ValueError, match="finite"):
        assess_evidence((), min_score=min_score)


def test_assess_evidence_rejects_non_positive_max_items() -> None:
    with pytest.raises(ValueError, match="max_items"):
        assess_evidence((), min_score=0.5, max_items=0)


def test_evidence_decision_requires_consistent_outcome(
    sample_results: tuple[SearchResult, ...],
) -> None:
    with pytest.raises(ValueError, match="abstention reason"):
        EvidenceDecision()

    with pytest.raises(ValueError, match="selected evidence"):
        EvidenceDecision(
            selected=sample_results[:1],
            abstention_reason=AbstentionReason.NO_EVIDENCE,
        )


def test_abstention_answer_contract_carries_no_citations(
    missing_evidence_case: SearchCaseFixture,
) -> None:
    decision = assess_evidence(
        missing_evidence_case.results,
        min_score=missing_evidence_case.relevance_threshold,
    )
    assert decision.abstention_reason is not None

    answer = Answer(
        text="The available documents do not cover that question.",
        disposition=AnswerDisposition.ABSTAINED,
        citations=[],
        language=DocumentLanguage.THAI,
        model_id="fake-chat-v1",
        prompt_version="rag-v1",
    )

    assert answer.disposition is AnswerDisposition.ABSTAINED
    assert answer.citations == []


def test_answered_contract_maps_sufficient_evidence_to_citations(
    sample_results: tuple[SearchResult, ...],
) -> None:
    decision = assess_evidence(sample_results, min_score=0.5, max_items=2)
    assert decision.abstention_reason is None

    citations = map_citations(["C1"], decision.selected)
    answer = Answer(
        text="Inspect the valve before restarting the line [C1].",
        disposition=AnswerDisposition.ANSWERED,
        citations=list(citations),
        language=DocumentLanguage.ENGLISH,
        model_id="fake-chat-v1",
        prompt_version="rag-v1",
    )

    assert answer.disposition is AnswerDisposition.ANSWERED
    assert len(answer.citations) == 1
    assert answer.citations[0].chunk_id == decision.selected[0].chunk.chunk_id
