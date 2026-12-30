"""Evidence selection and context assembly within configured caps."""

from collections.abc import Sequence

from aksara.domain.models import RetrievedContext, SearchResult


def assemble_context(
    question: str,
    results: Sequence[SearchResult],
    *,
    max_passages: int,
    max_tokens: int,
) -> RetrievedContext:
    """Select rank-ordered, deduplicated evidence within passage and token caps.

    Duplicate ``chunk_id`` values keep their first (highest-ranked) occurrence.
    Selection stops before exceeding either cap and marks ``truncated`` when an
    eligible passage was dropped by a cap.
    """
    if max_passages < 1:
        raise ValueError("max_passages must be at least 1")
    if max_tokens < 1:
        raise ValueError("max_tokens must be at least 1")

    ordered = sorted(results, key=lambda result: result.rank)
    selected: list[SearchResult] = []
    seen_chunk_ids: set[str] = set()
    token_count = 0
    truncated = False

    for result in ordered:
        chunk_id = result.chunk.chunk_id
        if chunk_id in seen_chunk_ids:
            continue
        seen_chunk_ids.add(chunk_id)
        if len(selected) >= max_passages or token_count + result.chunk.token_count > max_tokens:
            truncated = True
            break
        selected.append(result)
        token_count += result.chunk.token_count

    return RetrievedContext(
        question=question,
        results=selected,
        token_count=token_count,
        truncated=truncated,
        degraded=False,
    )
