"""Deterministic final ordering, reranker cutoff, and sequential ranking."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite

from aksara.domain.models import DocumentChunk, DocumentMetadata, SearchResult
from aksara.retrieval.diagnostics import RERANKER_UNAVAILABLE

RERANKER_SCORE_MIN = 0.0
RERANKER_SCORE_MAX = 4.0


@dataclass(frozen=True)
class RankingCandidate:
    """One authorized candidate with provider and optional reranker scores."""

    chunk: DocumentChunk
    document_metadata: DocumentMetadata
    provider_score: float
    reranker_score: float | None = None


@dataclass(frozen=True)
class RankingOutcome:
    """Final ordered results plus internal degradation signals."""

    results: tuple[SearchResult, ...]
    degraded_flags: frozenset[str]


def rank_candidates(
    candidates: Sequence[RankingCandidate],
    *,
    limit: int,
    min_rerank_score: float,
    semantic_requested: bool,
    reranker_failed: bool = False,
) -> RankingOutcome:
    """Apply reranker cutoff and deterministic tie-breaking to candidates."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if not 0.0 <= min_rerank_score <= 4.0:
        raise ValueError("min_rerank_score must be between 0 and 4")

    unique = _deduplicate_valid(candidates)
    degraded: set[str] = set()
    if reranker_failed:
        degraded.add(RERANKER_UNAVAILABLE)

    if semantic_requested and not reranker_failed and unique:
        semantic_scores_valid = all(
            candidate.reranker_score is not None
            and isfinite(candidate.reranker_score)
            and RERANKER_SCORE_MIN <= candidate.reranker_score <= RERANKER_SCORE_MAX
            for candidate in unique
        )
        if semantic_scores_valid:
            selected = [
                candidate
                for candidate in unique
                if candidate.reranker_score is not None
                and candidate.reranker_score >= min_rerank_score
            ]
            ordered = sorted(
                selected,
                key=lambda candidate: (
                    -(candidate.reranker_score or 0.0),
                    candidate.chunk.chunk_id,
                ),
            )
            results = tuple(
                SearchResult(
                    chunk=candidate.chunk,
                    document_metadata=candidate.document_metadata,
                    score=float(candidate.reranker_score or 0.0),
                    rank=rank,
                )
                for rank, candidate in enumerate(ordered[:limit], start=1)
            )
            return RankingOutcome(results=results, degraded_flags=frozenset(degraded))
        degraded.add(RERANKER_UNAVAILABLE)

    ordered_fallback = sorted(
        unique,
        key=lambda candidate: (-candidate.provider_score, candidate.chunk.chunk_id),
    )
    results = tuple(
        SearchResult(
            chunk=candidate.chunk,
            document_metadata=candidate.document_metadata,
            score=float(candidate.provider_score),
            rank=rank,
        )
        for rank, candidate in enumerate(ordered_fallback[:limit], start=1)
    )
    return RankingOutcome(results=results, degraded_flags=frozenset(degraded))


def assign_sequential_ranks(results: Sequence[SearchResult]) -> list[SearchResult]:
    """Renumber retained results from 1 while preserving score and order."""
    return [
        result.model_copy(update={"rank": rank}) for rank, result in enumerate(results, start=1)
    ]


def _deduplicate_valid(candidates: Sequence[RankingCandidate]) -> list[RankingCandidate]:
    seen: set[str] = set()
    unique: list[RankingCandidate] = []
    for candidate in candidates:
        if not isfinite(candidate.provider_score):
            continue
        chunk_id = candidate.chunk.chunk_id
        if chunk_id in seen:
            continue
        seen.add(chunk_id)
        unique.append(candidate)
    return unique
