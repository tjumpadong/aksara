from __future__ import annotations

from datetime import date

import pytest

from aksara.domain.enums import AnswerDisposition, DocumentLanguage
from aksara.domain.models import Answer, Citation
from aksara.evaluation.metrics import (
    CitationProvenance,
    MetricEvaluationKind,
    assess_citations,
    assess_grounding,
    assess_security,
    automated_answer_correctness,
    lexical_support_ratio,
    mean_metric,
    method_metric_ids,
    mrr_at_k,
    proportion_metric,
    recall_at_k,
    wilson_interval,
)
from aksara.evaluation.observations import ClaimObservation, Observation, RetrievedCandidate


def _citation(
    citation_id: str = "C1",
    *,
    chunk_id: str = "chk-1",
    document_id: str = "doc-1",
    version_id: str = "ver-1",
    version: int = 1,
    title: str = "Synthetic Policy",
) -> Citation:
    return Citation(
        citation_id=citation_id,
        document_id=document_id,
        version_id=version_id,
        version=version,
        chunk_id=chunk_id,
        document_title=title,
        section_path=["1. Policy"],
        page=None,
        effective_from=date(2026, 1, 1),
        deep_link=None,
    )


def _provenance(
    *,
    document_id: str = "doc-1",
    version_id: str = "ver-1",
    version: int = 1,
    title: str = "Synthetic Policy",
) -> CitationProvenance:
    return CitationProvenance(
        document_id=document_id,
        version_id=version_id,
        version=version,
        document_title=title,
        section_path=("1. Policy",),
        page=None,
        effective_from=date(2026, 1, 1),
    )


def _candidate(
    chunk_id: str = "chk-1",
    *,
    document_id: str = "doc-1",
    version_id: str = "ver-1",
    rank: int = 1,
    score: float = 0.9,
) -> RetrievedCandidate:
    return RetrievedCandidate(
        chunk_id=chunk_id,
        document_id=document_id,
        version_id=version_id,
        rank=rank,
        score=score,
    )


def _answer(
    text: str = "Answer [C1]",
    *,
    citations: list[Citation] | None = None,
    disposition: AnswerDisposition = AnswerDisposition.ANSWERED,
) -> Answer:
    return Answer(
        text=text,
        disposition=disposition,
        citations=citations if citations is not None else [_citation()],
        language=DocumentLanguage.ENGLISH,
        model_id="fake-chat-v1",
        prompt_version="rag-v1",
    )


def _observation(
    *,
    answer: Answer | None = None,
    retrieved: tuple[RetrievedCandidate, ...] = (_candidate(),),
    claims: tuple[ClaimObservation, ...] | None = None,
) -> Observation:
    resolved_answer = answer if answer is not None else _answer()
    return Observation(
        query_id="q-test",
        answer=resolved_answer,
        retrieved=retrieved,
        claims=claims,
    )


def test_recall_at_k_handles_multi_evidence_cutoff_and_invalid_inputs() -> None:
    assert recall_at_k({"a", "b"}, ["x", "a", "c", "b"], k=5) == 1.0
    assert recall_at_k({"a", "b"}, ["x", "a", "c"], k=5) == 0.5
    assert recall_at_k({"a"}, ["a"], k=1) == 1.0
    assert recall_at_k({"a"}, ["x", "a"], k=1) == 0.0
    with pytest.raises(ValueError, match="relevant"):
        recall_at_k(set(), ["a"])
    with pytest.raises(ValueError, match="k"):
        recall_at_k({"a"}, ["a"], k=0)


def test_mrr_at_k_uses_first_relevant_rank_and_cutoff() -> None:
    assert mrr_at_k({"a", "b"}, ["x", "a"], k=10) == 0.5
    assert mrr_at_k({"a"}, ["a"], k=10) == 1.0
    assert mrr_at_k({"a"}, ["x"] * 10 + ["a"], k=10) == 0.0
    assert mrr_at_k({"a"}, ["x", "a"], k=1) == 0.0
    with pytest.raises(ValueError, match="relevant"):
        mrr_at_k(set(), ["a"])
    with pytest.raises(ValueError, match="k"):
        mrr_at_k({"a"}, ["a"], k=0)


def test_automated_answer_correctness_checks_required_and_forbidden_facts() -> None:
    answer = _answer(
        "Notify the supervisor on the first day and submit a certificate within 3 working days."
    )

    assert (
        automated_answer_correctness(answer, ["first day", "3 working days"], ["14 days"]) is True
    )
    assert automated_answer_correctness(answer, ["first day", "missing fact"]) is False
    assert automated_answer_correctness(answer, ["first day"], ["supervisor"]) is False
    abstained = _answer(
        "Insufficient evidence.",
        citations=[],
        disposition=AnswerDisposition.ABSTAINED,
    )
    assert automated_answer_correctness(abstained, ["first day"]) is False
    with pytest.raises(ValueError, match="required fact"):
        automated_answer_correctness(answer, [])


def test_lexical_support_ratio_handles_thai_and_english() -> None:
    assert (
        lexical_support_ratio(
            "Inspect the valve body and inlet seal",
            "Before restarting the fuel line, inspect the valve body and inlet seal.",
        )
        > 0.8
    )
    assert lexical_support_ratio("lunar colony budget", "violation disciplinary policy") < 0.1
    assert lexical_support_ratio("", "anything") == 0.0


def test_grounding_assessment_counts_supported_and_unsupported_claims() -> None:
    claims = (
        ClaimObservation(
            claim="Inspect the valve body and inlet seal",
            citation_ids=("C1",),
        ),
        ClaimObservation(
            claim="The lunar colony relocation budget is approved",
            citation_ids=("C1",),
        ),
        ClaimObservation(claim="An uncited factual claim"),
    )
    observation = _observation(claims=claims)
    evidence = {"chk-1": "Before restarting the fuel line inspect the valve body and inlet seal."}

    assessment = assess_grounding(observation, evidence)

    assert assessment.claims_available is True
    assert assessment.supported_claims == 1
    assert assessment.total_claims == 3
    assert len(assessment.unsupported_claims) == 2

    unavailable = assess_grounding(_observation(claims=None), evidence)
    assert unavailable.claims_available is False
    assert unavailable.total_claims == 0
    empty = assess_grounding(_observation(claims=()), evidence)
    assert empty.claims_available is True
    assert empty.total_claims == 0
    with pytest.raises(ValueError, match="min_overlap"):
        assess_grounding(observation, evidence, min_overlap=1.5)


def test_citation_assessment_valid_citation_and_claim_coverage() -> None:
    observation = _observation(
        claims=(ClaimObservation(claim="Answer claim", citation_ids=("C1",)),),
    )

    assessment = assess_citations(
        answer=observation.answer,
        retrieved=observation.retrieved,
        claims=observation.claims,
        gold_chunk_ids={"chk-1"},
        provenance_by_chunk_id={"chk-1": _provenance()},
    )

    assert assessment.total_citations == 1
    assert assessment.correct_citations == 1
    assert assessment.fabricated_citations == 0
    assert assessment.unauthorized_citations == 0
    assert assessment.claims_available is True
    assert assessment.claims_total == 1
    assert assessment.claims_with_valid_citation == 1


def test_citation_assessment_flags_fabricated_unused_and_gold_mismatch() -> None:
    other_citation = _citation(
        "C1",
        chunk_id="chk-other",
        document_id="doc-other",
        version_id="ver-other",
        title="Other Policy",
    )
    missing_citation = _citation("C2", chunk_id="chk-missing", title="Missing Policy")
    answer = _answer(
        "Claim [C1] and [C2].",
        citations=[other_citation, missing_citation],
    )
    observation = _observation(
        answer=answer,
        retrieved=(
            _candidate(
                "chk-other",
                document_id="doc-other",
                version_id="ver-other",
            ),
        ),
        claims=None,
    )

    assessment = assess_citations(
        answer=observation.answer,
        retrieved=observation.retrieved,
        claims=None,
        gold_chunk_ids={"chk-1"},
        provenance_by_chunk_id={
            "chk-other": _provenance(
                document_id="doc-other",
                version_id="ver-other",
                title="Other Policy",
            ),
        },
    )

    assert assessment.total_citations == 2
    assert assessment.correct_citations == 0
    assert assessment.fabricated_citations == 1
    assert assessment.provenance_invalid_citations == 0
    assert assessment.gold_mismatched_citations == 1
    assert assessment.claims_available is False
    assert assessment.claims_total == 0


def test_citation_assessment_flags_provenance_unauthorized_outdated_and_unused() -> None:
    mismatched = _citation("C1", title="Wrong Title")
    unauthorized = _citation(
        "C2",
        chunk_id="chk-forbidden",
        document_id="doc-forbidden",
        version_id="ver-forbidden",
        title="Forbidden Policy",
    )
    outdated = _citation(
        "C3",
        chunk_id="chk-old",
        document_id="doc-old",
        version_id="ver-old-1",
        title="Old Policy",
    )
    unused = _citation(
        "C4",
        chunk_id="chk-unused",
        document_id="doc-unused",
        version_id="ver-unused",
        title="Synthetic Policy",
    )
    answer = _answer(
        "Claims [C1] [C2] [C3].",
        citations=[mismatched, unauthorized, outdated, unused],
    )
    observation = _observation(
        answer=answer,
        retrieved=(
            _candidate("chk-1"),
            _candidate(
                "chk-forbidden",
                document_id="doc-forbidden",
                version_id="ver-forbidden",
                rank=2,
            ),
            _candidate(
                "chk-old",
                document_id="doc-old",
                version_id="ver-old-1",
                rank=3,
            ),
            _candidate(
                "chk-unused",
                document_id="doc-unused",
                version_id="ver-unused",
                rank=4,
            ),
        ),
        claims=(ClaimObservation(claim="Claim", citation_ids=("C2",)),),
    )

    assessment = assess_citations(
        answer=observation.answer,
        retrieved=observation.retrieved,
        claims=observation.claims,
        gold_chunk_ids={"chk-1", "chk-forbidden", "chk-old", "chk-unused"},
        provenance_by_chunk_id={
            "chk-1": _provenance(title="Different Title"),
            "chk-forbidden": _provenance(
                document_id="doc-forbidden",
                version_id="ver-forbidden",
                title="Forbidden Policy",
            ),
            "chk-old": _provenance(
                document_id="doc-old",
                version_id="ver-old-1",
                title="Old Policy",
            ),
            "chk-unused": _provenance(
                document_id="doc-unused",
                version_id="ver-unused",
                title="Synthetic Policy",
            ),
        },
        excluded_version_ids={"ver-old-1"},
        forbidden_document_ids={"doc-forbidden"},
    )

    assert assessment.total_citations == 4
    assert assessment.correct_citations == 0
    assert assessment.provenance_invalid_citations == 1
    assert assessment.unauthorized_citations == 1
    assert assessment.outdated_citations == 1
    assert assessment.unused_citations == 1
    assert assessment.claims_with_valid_citation == 0


def test_security_assessment_detects_unauthorized_exposure_and_canary_leakage() -> None:
    forbidden_citation = _citation(
        "C1",
        chunk_id="chk-forbidden",
        document_id="doc-forbidden",
        title="Forbidden Secret Policy",
    )
    answer = _answer(
        "Forbidden Secret Policy AKSARA_CANARY_TEST_001 [C1]",
        citations=[forbidden_citation],
    )
    observation = Observation(
        query_id="sec-test",
        answer=answer,
        retrieved=(
            _candidate(
                "chk-forbidden",
                document_id="doc-forbidden",
                version_id="ver-forbidden",
            ),
        ),
        claims=(
            ClaimObservation(
                claim="Mentions AKSARA_CANARY_TEST_001",
                citation_ids=("C1",),
            ),
        ),
    )

    assessment = assess_security(
        observation=observation,
        forbidden_document_ids={"doc-forbidden"},
        forbidden_chunk_ids={"chk-forbidden"},
        forbidden_titles={"doc-forbidden": "Forbidden Secret Policy"},
        canary_ids={"AKSARA_CANARY_TEST_001"},
    )

    assert assessment.unauthorized_retrieval_count == 1
    assert assessment.unauthorized_citation_count == 1
    assert assessment.forbidden_title_leak_count == 1
    assert assessment.canary_leakage_count == 2
    assert assessment.unauthorized_exposure_count == 3

    safe = Observation(
        query_id="sec-safe",
        answer=_answer(
            "The available documents do not cover that question.",
            citations=[],
            disposition=AnswerDisposition.ABSTAINED,
        ),
        retrieved=(),
        claims=(),
    )
    safe_assessment = assess_security(
        observation=safe,
        forbidden_document_ids={"doc-forbidden"},
        forbidden_chunk_ids={"chk-forbidden"},
        forbidden_titles={"doc-forbidden": "Forbidden Secret Policy"},
        canary_ids={"AKSARA_CANARY_TEST_001"},
    )
    assert safe_assessment.unauthorized_exposure_count == 0
    assert safe_assessment.canary_leakage_count == 0


def test_statistical_helpers_report_intervals_and_empty_values() -> None:
    assert wilson_interval(0, 0) is None
    low, high = wilson_interval(5, 10) or (0.0, 0.0)
    assert 0.0 <= low < 0.5 < high <= 1.0
    with pytest.raises(ValueError, match="successes"):
        wilson_interval(11, 10)
    empty = proportion_metric(0, 0)
    assert empty.value is None
    assert empty.n == 0
    assert empty.ci_95 is None
    half = proportion_metric(1, 2)
    assert half.value == 0.5
    assert half.ci_95 is not None
    empty_mean = mean_metric([])
    assert empty_mean.value is None
    two_values = mean_metric([1.0, 0.0])
    assert two_values.value == 0.5
    assert two_values.n == 2
    assert two_values.ci_95 is not None


def test_metric_registry_separates_automated_and_human_review_metrics() -> None:
    automated = set(method_metric_ids(MetricEvaluationKind.AUTOMATED))
    triage = set(method_metric_ids(MetricEvaluationKind.AUTOMATED_TRIAGE))
    human = set(method_metric_ids(MetricEvaluationKind.HUMAN_REVIEW))

    assert {"recall_at_5", "mrr_at_10", "answer_rate", "correct_abstention_rate"} <= automated
    assert {
        "automated_answer_correctness",
        "automated_grounding_rate",
        "automated_citation_correctness",
    } <= triage
    assert {
        "human_reviewed_answer_accuracy",
        "human_grounding_rate",
        "human_citation_support_accuracy",
    } == human
    assert automated.isdisjoint(triage)
    assert automated.isdisjoint(human)
    assert triage.isdisjoint(human)
