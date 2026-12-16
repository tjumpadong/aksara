"""Citation marker parsing, label ordering, and provenance mapping."""

import re
from collections.abc import Sequence
from urllib.parse import urlparse

from aksara.domain.errors import UnknownCitationError
from aksara.domain.models import Citation, SearchResult

_CITATION_PATTERN = re.compile(r"\[([A-Za-z0-9_-]{1,128})\]")


def extract_citation_ids(answer_text: str) -> tuple[str, ...]:
    """Return bracket citation labels in appearance order."""
    return tuple(_CITATION_PATTERN.findall(answer_text))


def supplied_labels(count: int) -> frozenset[str]:
    """Return the supplied evidence labels ``C1..Cn``."""
    return frozenset(f"C{index}" for index in range(1, count + 1))


def sort_citation_ids(citation_ids: Sequence[str]) -> tuple[str, ...]:
    """Deduplicate supplied labels and order them by numeric label."""
    unique = set(citation_ids)
    return tuple(sorted(unique, key=_label_order))


def _label_order(label: str) -> int:
    return int(label[1:])


def _absolute_deep_link(source_reference: str) -> str | None:
    parsed = urlparse(source_reference)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return source_reference
    return None


def _citation_from_result(citation_id: str, result: SearchResult) -> Citation:
    chunk = result.chunk
    metadata = result.document_metadata
    return Citation(
        citation_id=citation_id,
        document_id=chunk.document_id,
        version_id=chunk.version_id,
        version=chunk.version,
        chunk_id=chunk.chunk_id,
        document_title=metadata.title,
        section_path=list(chunk.section_path),
        page=chunk.page,
        effective_from=metadata.effective_from,
        deep_link=_absolute_deep_link(metadata.source_reference),
    )


def map_citations(
    citation_ids: Sequence[str],
    results: Sequence[SearchResult],
) -> tuple[Citation, ...]:
    """Map validated labels to supplied evidence provenance in label order.

    Unknown labels raise ``UnknownCitationError``; duplicate labels collapse to
    one citation.
    """
    label_to_result = {f"C{index}": result for index, result in enumerate(results, start=1)}
    for citation_id in citation_ids:
        if citation_id not in label_to_result:
            raise UnknownCitationError(f"citation {citation_id!r} does not match supplied evidence")
    ordered_ids = sort_citation_ids(citation_ids)
    return tuple(
        _citation_from_result(citation_id, label_to_result[citation_id])
        for citation_id in ordered_ids
    )
