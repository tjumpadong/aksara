from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, HttpUrl, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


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

    aksara_business_timezone: str = "Asia/Bangkok"
    aksara_thai_tokenizer_engine: str = "newmm"
    aksara_embedding_dimensions: int = Field(default=3072, gt=0)
    aksara_search_candidate_limit: int = Field(default=50, ge=1, le=1000)
    aksara_search_rerank_min_score: float = Field(default=2.0, ge=0.0, le=4.0)
    aksara_retrieval_result_limit: int = Field(default=20, ge=1, le=100)
    aksara_search_timeout_seconds: float = Field(default=5.0, gt=0.0)
    aksara_search_max_retries: int = Field(default=1, ge=0, le=10)
    aksara_embedding_timeout_seconds: float = Field(default=10.0, gt=0.0)
    aksara_embedding_max_retries: int = Field(default=2, ge=0, le=10)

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

    @field_validator("aksara_business_timezone")
    @classmethod
    def _validate_business_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("AKSARA_BUSINESS_TIMEZONE must be a valid IANA timezone name") from exc
        return value

    @field_validator("aksara_thai_tokenizer_engine")
    @classmethod
    def _validate_thai_tokenizer_engine(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("AKSARA_THAI_TOKENIZER_ENGINE must not be empty")
        return value.strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
