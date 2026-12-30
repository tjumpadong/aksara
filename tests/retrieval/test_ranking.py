from aksara.retrieval.diagnostics import RERANKER_UNAVAILABLE
from aksara.retrieval.ranking import (
    RankingCandidate,
    assign_sequential_ranks,
    rank_candidates,
)
from tests.support.builders import make_chunk, make_metadata, make_search_result


def _candidate(
    chunk_id: str,
    *,
    provider_score: float,
    reranker_score: float | None = None,
) -> RankingCandidate:
    return RankingCandidate(
        chunk=make_chunk(chunk_id=chunk_id, text=f"text {chunk_id}"),
        document_metadata=make_metadata(),
        provider_score=provider_score,
        reranker_score=reranker_score,
    )


def test_semantic_scores_order_results_filter_cutoff_and_assign_ranks() -> None:
    candidates = [
        _candidate("chunk-c", provider_score=0.9, reranker_score=1.9),
        _candidate("chunk-b", provider_score=0.5, reranker_score=3.0),
        _candidate("chunk-a", provider_score=0.4, reranker_score=3.0),
        _candidate("chunk-d", provider_score=0.2, reranker_score=2.0),
    ]

    outcome = rank_candidates(
        candidates,
        limit=3,
        min_rerank_score=2.0,
        semantic_requested=True,
    )

    assert [result.chunk.chunk_id for result in outcome.results] == [
        "chunk-a",
        "chunk-b",
        "chunk-d",
    ]
    assert [result.rank for result in outcome.results] == [1, 2, 3]
    assert [result.score for result in outcome.results] == [3.0, 3.0, 2.0]
    assert outcome.degraded_flags == frozenset()


def test_candidates_below_reranker_cutoff_return_empty_results() -> None:
    outcome = rank_candidates(
        [_candidate("chunk-a", provider_score=0.9, reranker_score=1.99)],
        limit=5,
        min_rerank_score=2.0,
        semantic_requested=True,
    )

    assert outcome.results == ()
    assert outcome.degraded_flags == frozenset()


def test_missing_reranker_scores_fall_back_to_fused_order_without_threshold() -> None:
    candidates = [
        _candidate("chunk-b", provider_score=0.8, reranker_score=None),
        _candidate("chunk-a", provider_score=0.3, reranker_score=3.5),
    ]

    outcome = rank_candidates(
        candidates,
        limit=5,
        min_rerank_score=2.0,
        semantic_requested=True,
    )

    assert [result.chunk.chunk_id for result in outcome.results] == ["chunk-b", "chunk-a"]
    assert [result.score for result in outcome.results] == [0.8, 0.3]
    assert outcome.degraded_flags == frozenset({RERANKER_UNAVAILABLE})


def test_out_of_range_reranker_score_does_not_get_invented_or_filtered() -> None:
    outcome = rank_candidates(
        [_candidate("chunk-a", provider_score=0.7, reranker_score=4.5)],
        limit=5,
        min_rerank_score=2.0,
        semantic_requested=True,
    )

    assert [result.chunk.chunk_id for result in outcome.results] == ["chunk-a"]
    assert outcome.results[0].score == 0.7
    assert outcome.degraded_flags == frozenset({RERANKER_UNAVAILABLE})


def test_reranker_failure_keeps_fused_order_and_records_degradation() -> None:
    candidates = [
        _candidate("chunk-a", provider_score=0.4, reranker_score=3.9),
        _candidate("chunk-b", provider_score=0.9, reranker_score=1.0),
    ]

    outcome = rank_candidates(
        candidates,
        limit=5,
        min_rerank_score=2.0,
        semantic_requested=True,
        reranker_failed=True,
    )

    assert [result.chunk.chunk_id for result in outcome.results] == ["chunk-b", "chunk-a"]
    assert [result.rank for result in outcome.results] == [1, 2]
    assert [result.score for result in outcome.results] == [0.9, 0.4]
    assert outcome.degraded_flags == frozenset({RERANKER_UNAVAILABLE})


def test_fused_score_ties_break_by_chunk_id_and_limit_applies() -> None:
    candidates = [
        _candidate("chunk-c", provider_score=0.5),
        _candidate("chunk-a", provider_score=0.5),
        _candidate("chunk-b", provider_score=0.5),
    ]

    outcome = rank_candidates(
        candidates,
        limit=2,
        min_rerank_score=2.0,
        semantic_requested=False,
    )

    assert [result.chunk.chunk_id for result in outcome.results] == ["chunk-a", "chunk-b"]


def test_duplicate_chunk_ids_and_non_finite_scores_are_excluded() -> None:
    candidates = [
        _candidate("chunk-a", provider_score=0.9),
        _candidate("chunk-a", provider_score=0.1),
        _candidate("chunk-b", provider_score=float("nan")),
    ]

    outcome = rank_candidates(
        candidates,
        limit=5,
        min_rerank_score=2.0,
        semantic_requested=False,
    )

    assert [result.chunk.chunk_id for result in outcome.results] == ["chunk-a"]
    assert outcome.results[0].score == 0.9


def test_assign_sequential_ranks_preserves_scores_and_order() -> None:
    results = [
        make_search_result(chunk=make_chunk(chunk_id="chunk-b"), score=0.8, rank=4),
        make_search_result(chunk=make_chunk(chunk_id="chunk-a"), score=0.6, rank=7),
    ]

    renumbered = assign_sequential_ranks(results)

    assert [result.rank for result in renumbered] == [1, 2]
    assert [result.score for result in renumbered] == [0.8, 0.6]
    assert [result.chunk.chunk_id for result in renumbered] == ["chunk-b", "chunk-a"]
