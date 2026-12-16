"""Internal retrieval diagnostics that never contain query text or content."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

DENSE_UNAVAILABLE = "dense_unavailable"
RERANKER_UNAVAILABLE = "reranker_unavailable"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DiagnosticScore:
    """Opaque candidate identifier with the final score and rank used."""

    chunk_id: str
    score: float
    rank: int


@dataclass(frozen=True)
class SearchDiagnostics:
    """Per-query evaluation trace with identifiers, counts, and timings only."""

    outcome: str
    policy_version: str
    filter_hash: str
    business_date: date
    candidate_limit: int
    returned_count: int
    degraded_flags: tuple[str, ...] = ()
    stage_timings_ms: dict[str, float] = field(default_factory=dict)
    scores: tuple[DiagnosticScore, ...] = ()
    error_code: str | None = None
    request_id: str = "-"
    candidate_count: int = 0
    eligible_count: int = 0


DiagnosticsSink = Callable[[SearchDiagnostics], None]


def emit_diagnostics(
    sink: DiagnosticsSink | None,
    diagnostics: SearchDiagnostics,
) -> None:
    """Deliver diagnostics on a best-effort basis without affecting retrieval."""
    if sink is None:
        return
    try:
        sink(diagnostics)
    except Exception as exc:
        logger.warning("Retrieval diagnostics sink failed: %s", type(exc).__name__)
