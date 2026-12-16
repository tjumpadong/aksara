import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlparse

from aksara.domain.models import Citation, SearchResult
from tests.support.errors import UnknownCitationError

_CITATION_PATTERN = re.compile(r"\[([A-Za-z0-9_-]{1,128})\]")


def extract_citation_ids(answer_text: str) -> tuple[str, ...]:
    return tuple(_CITATION_PATTERN.findall(answer_text))


class AbstentionReason(StrEnum):
    NO_EVIDENCE = "no_evidence"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


@dataclass(frozen=True, slots=True)
class EvidenceDecision:
    selected: tuple[SearchResult, ...] = ()
    abstention_reason: AbstentionReason | None = None

    def __post_init__(self) -> None:
        if self.selected and self.abstention_reason is not None:
            raise ValueError("selected evidence cannot also carry an abstention reason")
        if not self.selected and self.abstention_reason is None:
            raise ValueError("empty evidence requires an abstention reason")


def _deep_link(source_reference: str) -> str | None:
    parsed = urlparse(source_reference)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return source_reference
    return None


def map_citations(
    citation_ids: Sequence[str],
    results: Sequence[SearchResult],
) -> tuple[Citation, ...]:
    label_to_entry = {f"C{index}": (index, result) for index, result in enumerate(results, start=1)}
    unique_ids: set[str] = set()
    for citation_id in citation_ids:
        if citation_id not in label_to_entry:
            raise UnknownCitationError(f"citation {citation_id!r} does not match supplied evidence")
        unique_ids.add(citation_id)

    ordered_ids = sorted(
        unique_ids,
        key=lambda citation_id: label_to_entry[citation_id][0],
    )
    citations: list[Citation] = []
    for citation_id in ordered_ids:
        _, result = label_to_entry[citation_id]
        chunk = result.chunk
        citations.append(
            Citation(
                citation_id=citation_id,
                document_id=chunk.document_id,
                version_id=chunk.version_id,
                version=chunk.version,
                chunk_id=chunk.chunk_id,
                document_title=result.document_metadata.title,
                section_path=list(chunk.section_path),
                page=chunk.page,
                effective_from=result.document_metadata.effective_from,
                deep_link=_deep_link(result.document_metadata.source_reference),
            )
        )
    return tuple(citations)


def assess_evidence(
    results: Sequence[SearchResult],
    *,
    min_score: float,
    max_items: int = 5,
) -> EvidenceDecision:
    if not math.isfinite(min_score):
        raise ValueError("min_score must be finite")
    if max_items < 1:
        raise ValueError("max_items must be at least 1")
    if not results:
        return EvidenceDecision(abstention_reason=AbstentionReason.NO_EVIDENCE)

    selected = tuple(result for result in results if result.score >= min_score)[:max_items]
    if not selected:
        return EvidenceDecision(
            abstention_reason=AbstentionReason.INSUFFICIENT_EVIDENCE,
        )
    return EvidenceDecision(selected=selected)
