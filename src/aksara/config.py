from functools import lru_cache
from typing import Literal

from pydantic import HttpUrl, SecretStr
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
