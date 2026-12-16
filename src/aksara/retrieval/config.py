"""Retrieval configuration shared by the search adapter and orchestrator."""

from dataclasses import dataclass
from typing import Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aksara.config import Settings

DEFAULT_SEMANTIC_CONFIGURATION_NAME = "aksara-semantic"


@dataclass(frozen=True)
class RetrievalConfig:
    """Validated retrieval settings derived from environment configuration.

    Defaults follow the MVP retrieval specification and operations
    specification. Values may be overridden by tests or application
    configuration; invalid values fail fast with the setting name.
    """

    business_timezone: str = "Asia/Bangkok"
    thai_tokenizer_engine: str = "newmm"
    embedding_dimensions: int = 3072
    search_candidate_limit: int = 50
    search_rerank_min_score: float = 2.0
    retrieval_result_limit: int = 20
    search_timeout_seconds: float = 5.0
    search_max_retries: int = 1
    embedding_timeout_seconds: float = 10.0
    embedding_max_retries: int = 2
    index_name: str = "aksara-chunks"
    semantic_configuration_name: str = DEFAULT_SEMANTIC_CONFIGURATION_NAME

    def __post_init__(self) -> None:
        self._validate_timezone()
        if not self.thai_tokenizer_engine.strip():
            raise ValueError("AKSARA_THAI_TOKENIZER_ENGINE must not be empty")
        if self.embedding_dimensions < 1:
            raise ValueError("AKSARA_EMBEDDING_DIMENSIONS must be greater than 0")
        if not 1 <= self.search_candidate_limit <= 1000:
            raise ValueError("AKSARA_SEARCH_CANDIDATE_LIMIT must be between 1 and 1000")
        if not 0.0 <= self.search_rerank_min_score <= 4.0:
            raise ValueError("AKSARA_SEARCH_RERANK_MIN_SCORE must be between 0 and 4")
        if not 1 <= self.retrieval_result_limit <= 100:
            raise ValueError("AKSARA_RETRIEVAL_RESULT_LIMIT must be between 1 and 100")
        if self.search_timeout_seconds <= 0.0:
            raise ValueError("AKSARA_SEARCH_TIMEOUT_SECONDS must be greater than 0")
        if not 0 <= self.search_max_retries <= 10:
            raise ValueError("AKSARA_SEARCH_MAX_RETRIES must be between 0 and 10")
        if self.embedding_timeout_seconds <= 0.0:
            raise ValueError("AKSARA_EMBEDDING_TIMEOUT_SECONDS must be greater than 0")
        if not 0 <= self.embedding_max_retries <= 10:
            raise ValueError("AKSARA_EMBEDDING_MAX_RETRIES must be between 0 and 10")
        if not self.index_name.strip():
            raise ValueError("AZURE_SEARCH_INDEX_NAME must not be empty")
        if not self.semantic_configuration_name.strip():
            raise ValueError("semantic_configuration_name must not be empty")

    def _validate_timezone(self) -> None:
        try:
            ZoneInfo(self.business_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("AKSARA_BUSINESS_TIMEZONE must be a valid IANA timezone name") from exc

    @property
    def timezone(self) -> ZoneInfo:
        """Return the configured business timezone."""
        return ZoneInfo(self.business_timezone)

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Build retrieval configuration from application settings."""
        return cls(
            business_timezone=settings.aksara_business_timezone,
            thai_tokenizer_engine=settings.aksara_thai_tokenizer_engine,
            embedding_dimensions=settings.aksara_embedding_dimensions,
            search_candidate_limit=settings.aksara_search_candidate_limit,
            search_rerank_min_score=settings.aksara_search_rerank_min_score,
            retrieval_result_limit=settings.aksara_retrieval_result_limit,
            search_timeout_seconds=settings.aksara_search_timeout_seconds,
            search_max_retries=settings.aksara_search_max_retries,
            embedding_timeout_seconds=settings.aksara_embedding_timeout_seconds,
            embedding_max_retries=settings.aksara_embedding_max_retries,
            index_name=settings.azure_search_index_name,
        )
