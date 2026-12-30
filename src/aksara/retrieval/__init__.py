"""Retrieval engine components behind the shared SearchProvider contract."""

from aksara.retrieval.authorization import AuthorizationPolicy, is_effective
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.diagnostics import SearchDiagnostics
from aksara.retrieval.filters import (
    CompiledSearchFilter,
    SearchFilterCompiler,
    business_date_for,
)
from aksara.retrieval.mapping import (
    SearchIndexRecord,
    map_index_record,
    map_indexed_chunk,
    to_search_result,
)
from aksara.retrieval.normalization import (
    LexicalAnalysis,
    ThaiLexicalProcessor,
    normalize_display_text,
)
from aksara.retrieval.orchestrator import RetrievalOrchestrator
from aksara.retrieval.ranking import RankingCandidate, RankingOutcome, rank_candidates

__all__ = [
    "AuthorizationPolicy",
    "CompiledSearchFilter",
    "LexicalAnalysis",
    "RankingCandidate",
    "RankingOutcome",
    "RetrievalConfig",
    "RetrievalOrchestrator",
    "SearchDiagnostics",
    "SearchFilterCompiler",
    "SearchIndexRecord",
    "ThaiLexicalProcessor",
    "business_date_for",
    "is_effective",
    "map_index_record",
    "map_indexed_chunk",
    "normalize_display_text",
    "rank_candidates",
    "to_search_result",
]
