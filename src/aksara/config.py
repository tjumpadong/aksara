from functools import lru_cache
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AliasChoices,
    Field,
    HttpUrl,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def _aksara_alias(field_name: str) -> AliasChoices:
    """Read a setting from AKSARA_<NAME> or its Python field name."""
    return AliasChoices(f"AKSARA_{field_name.upper()}", field_name)


def _setting_name(info: ValidationInfo) -> str:
    field_name = info.field_name or "setting"
    return f"AKSARA_{field_name.upper()}"


class ConfigurationError(ValueError):
    """Raised when a feature is enabled without its required configuration."""

    def __init__(self, setting: str) -> None:
        self.setting = setting
        super().__init__(
            f"{setting} is required for this feature; set it in the environment or .env file"
        )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_ignore_empty=True,
        extra="ignore",
    )

    app_name: str = "aksara"
    app_env: Environment = "development"
    log_level: LogLevel = "INFO"

    azure_tenant_id: str | None = None
    azure_client_id: str | None = None
    azure_key_vault_url: HttpUrl | None = None

    azure_openai_endpoint: HttpUrl | None = None
    azure_openai_api_version: str | None = None
    azure_openai_chat_deployment: str = "chat"
    azure_openai_embedding_deployment: str = "embedding"

    azure_search_endpoint: HttpUrl | None = None
    azure_search_index_name: str = "aksara-chunks"

    azure_storage_account_url: HttpUrl | None = None
    azure_storage_container: str = "documents"

    azure_service_bus_namespace: str | None = None
    azure_service_bus_ingestion_queue: str = "ingestion"

    azure_document_intelligence_endpoint: HttpUrl | None = None

    database_url: SecretStr | None = None

    auth_issuer: HttpUrl | None = None
    auth_audience: str | None = None

    otel_exporter_otlp_endpoint: HttpUrl | None = None
    otel_service_name: str = "aksara-api"

    langfuse_host: HttpUrl | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None

    observability_console_export: bool = Field(
        default=False,
        validation_alias=_aksara_alias("observability_console_export"),
    )
    observability_metrics_interval_seconds: float = Field(
        default=60.0,
        validation_alias=_aksara_alias("observability_metrics_interval_seconds"),
    )
    llm_input_cost_per_million_usd: float = Field(
        default=0.0,
        validation_alias=_aksara_alias("llm_input_cost_per_million_usd"),
    )
    llm_output_cost_per_million_usd: float = Field(
        default=0.0,
        validation_alias=_aksara_alias("llm_output_cost_per_million_usd"),
    )

    max_upload_bytes: int = Field(
        default=26_214_400,
        validation_alias=_aksara_alias("max_upload_bytes"),
    )
    business_timezone: str = Field(
        default="Asia/Bangkok",
        validation_alias=_aksara_alias("business_timezone"),
    )
    ingestion_pipeline_version: str = Field(
        default="mvp-1",
        validation_alias=_aksara_alias("ingestion_pipeline_version"),
    )
    chunk_max_tokens: int = Field(
        default=500,
        validation_alias=_aksara_alias("chunk_max_tokens"),
    )
    chunk_overlap_tokens: int = Field(
        default=0,
        validation_alias=_aksara_alias("chunk_overlap_tokens"),
    )
    tokenizer_encoding: str = Field(
        default="cl100k_base",
        validation_alias=_aksara_alias("tokenizer_encoding"),
    )
    thai_tokenizer_engine: str = Field(
        default="newmm",
        validation_alias=_aksara_alias("thai_tokenizer_engine"),
    )
    embedding_dimensions: int = Field(
        default=3072,
        validation_alias=_aksara_alias("embedding_dimensions"),
    )
    embedding_batch_size: int = Field(
        default=32,
        validation_alias=_aksara_alias("embedding_batch_size"),
    )
    search_candidate_limit: int = Field(
        default=50,
        validation_alias=_aksara_alias("search_candidate_limit"),
    )
    search_rerank_min_score: float = Field(
        default=2.0,
        validation_alias=_aksara_alias("search_rerank_min_score"),
    )
    retrieval_result_limit: int = Field(
        default=20,
        validation_alias=_aksara_alias("retrieval_result_limit"),
    )
    max_evidence_passages: int = Field(
        default=8,
        validation_alias=_aksara_alias("max_evidence_passages"),
    )
    max_context_tokens: int = Field(
        default=6000,
        validation_alias=_aksara_alias("max_context_tokens"),
    )
    max_answer_tokens: int = Field(
        default=800,
        validation_alias=_aksara_alias("max_answer_tokens"),
    )
    prompt_version: str = Field(
        default="rag-v1",
        validation_alias=_aksara_alias("prompt_version"),
    )
    ingest_max_attempts: int = Field(
        default=5,
        validation_alias=_aksara_alias("ingest_max_attempts"),
    )
    ingest_retry_base_seconds: int = Field(
        default=30,
        validation_alias=_aksara_alias("ingest_retry_base_seconds"),
    )
    ingest_retry_max_seconds: int = Field(
        default=1800,
        validation_alias=_aksara_alias("ingest_retry_max_seconds"),
    )
    activation_sweep_seconds: int = Field(
        default=60,
        validation_alias=_aksara_alias("activation_sweep_seconds"),
    )
    auth_jwks_cache_seconds: int = Field(
        default=300,
        validation_alias=_aksara_alias("auth_jwks_cache_seconds"),
    )
    auth_principal_claim: str = Field(
        default="sub",
        validation_alias=_aksara_alias("auth_principal_claim"),
    )
    auth_roles_claim: str = Field(
        default="roles",
        validation_alias=_aksara_alias("auth_roles_claim"),
    )
    auth_groups_claim: str = Field(
        default="groups",
        validation_alias=_aksara_alias("auth_groups_claim"),
    )
    auth_department_claim: str = Field(
        default="department",
        validation_alias=_aksara_alias("auth_department_claim"),
    )
    search_timeout_seconds: float = Field(
        default=5.0,
        validation_alias=_aksara_alias("search_timeout_seconds"),
    )
    search_max_retries: int = Field(
        default=1,
        validation_alias=_aksara_alias("search_max_retries"),
    )
    embedding_timeout_seconds: float = Field(
        default=10.0,
        validation_alias=_aksara_alias("embedding_timeout_seconds"),
    )
    embedding_max_retries: int = Field(
        default=2,
        validation_alias=_aksara_alias("embedding_max_retries"),
    )
    llm_timeout_seconds: float = Field(
        default=20.0,
        validation_alias=_aksara_alias("llm_timeout_seconds"),
    )
    llm_max_retries: int = Field(
        default=2,
        validation_alias=_aksara_alias("llm_max_retries"),
    )

    @field_validator("auth_issuer")
    @classmethod
    def _validate_auth_issuer(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is None:
            return None
        if value.scheme != "https" and value.host not in {"localhost", "127.0.0.1"}:
            raise ValueError(
                "AUTH_ISSUER must use https; http is allowed only for loopback development issuers"
            )
        return value

    @field_validator("auth_audience")
    @classmethod
    def _validate_auth_audience(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("AUTH_AUDIENCE must not be empty")
        return trimmed

    @field_validator("business_timezone")
    @classmethod
    def _validate_business_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("AKSARA_BUSINESS_TIMEZONE must be a valid IANA timezone") from exc
        return value

    @field_validator(
        "max_upload_bytes",
        "chunk_max_tokens",
        "embedding_dimensions",
        "embedding_batch_size",
        "max_evidence_passages",
        "max_context_tokens",
        "max_answer_tokens",
        "ingest_max_attempts",
        "ingest_retry_base_seconds",
        "ingest_retry_max_seconds",
        "activation_sweep_seconds",
    )
    @classmethod
    def _validate_positive_integer(cls, value: int, info: ValidationInfo) -> int:
        if value < 1:
            raise ValueError(f"{_setting_name(info)} must be greater than 0")
        return value

    @field_validator("auth_jwks_cache_seconds")
    @classmethod
    def _validate_auth_jwks_cache_seconds(cls, value: int) -> int:
        if not 1 <= value <= 300:
            raise ValueError("AKSARA_AUTH_JWKS_CACHE_SECONDS must be between 1 and 300")
        return value

    @field_validator("search_candidate_limit")
    @classmethod
    def _validate_search_candidate_limit(cls, value: int) -> int:
        if not 1 <= value <= 1000:
            raise ValueError("AKSARA_SEARCH_CANDIDATE_LIMIT must be between 1 and 1000")
        return value

    @field_validator("retrieval_result_limit")
    @classmethod
    def _validate_retrieval_result_limit(cls, value: int) -> int:
        if not 1 <= value <= 100:
            raise ValueError("AKSARA_RETRIEVAL_RESULT_LIMIT must be between 1 and 100")
        return value

    @field_validator("chunk_overlap_tokens")
    @classmethod
    def _validate_chunk_overlap_tokens(cls, value: int) -> int:
        if value < 0:
            raise ValueError("AKSARA_CHUNK_OVERLAP_TOKENS must be 0 or greater")
        return value

    @field_validator(
        "llm_input_cost_per_million_usd",
        "llm_output_cost_per_million_usd",
    )
    @classmethod
    def _validate_non_negative_cost(cls, value: float, info: ValidationInfo) -> float:
        if value < 0:
            raise ValueError(f"{_setting_name(info)} must be 0 or greater")
        return value

    @field_validator("search_rerank_min_score")
    @classmethod
    def _validate_rerank_min_score(cls, value: float) -> float:
        if not 0.0 <= value <= 4.0:
            raise ValueError("AKSARA_SEARCH_RERANK_MIN_SCORE must be between 0 and 4")
        return value

    @field_validator(
        "search_timeout_seconds",
        "embedding_timeout_seconds",
        "llm_timeout_seconds",
        "observability_metrics_interval_seconds",
    )
    @classmethod
    def _validate_positive_timeout(cls, value: float, info: ValidationInfo) -> float:
        if value <= 0:
            raise ValueError(f"{_setting_name(info)} must be greater than 0")
        return value

    @field_validator("search_max_retries", "embedding_max_retries", "llm_max_retries")
    @classmethod
    def _validate_retry_budget(cls, value: int, info: ValidationInfo) -> int:
        if not 0 <= value <= 10:
            raise ValueError(f"{_setting_name(info)} must be between 0 and 10")
        return value

    @field_validator(
        "ingestion_pipeline_version",
        "tokenizer_encoding",
        "thai_tokenizer_engine",
        "prompt_version",
        "auth_principal_claim",
        "auth_roles_claim",
        "auth_groups_claim",
        "auth_department_claim",
    )
    @classmethod
    def _validate_non_empty_string(cls, value: str, info: ValidationInfo) -> str:
        if not value.strip():
            raise ValueError(f"{_setting_name(info)} must not be empty")
        return value.strip()

    @model_validator(mode="after")
    def _validate_cross_field_rules(self) -> Self:
        if self.chunk_overlap_tokens >= self.chunk_max_tokens:
            raise ValueError(
                "AKSARA_CHUNK_OVERLAP_TOKENS must be less than AKSARA_CHUNK_MAX_TOKENS"
            )
        if self.ingest_retry_max_seconds < self.ingest_retry_base_seconds:
            raise ValueError(
                "AKSARA_INGEST_RETRY_MAX_SECONDS must be at least AKSARA_INGEST_RETRY_BASE_SECONDS"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def require_database_url(settings: Settings) -> str:
    """Return the configured PostgreSQL DSN or raise naming DATABASE_URL."""
    if settings.database_url is None:
        raise ConfigurationError("DATABASE_URL")
    value = settings.database_url.get_secret_value().strip()
    if not value:
        raise ConfigurationError("DATABASE_URL")
    return value
