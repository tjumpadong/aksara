from typing import Any

import pytest
from pydantic import ValidationError

from aksara.config import ConfigurationError, Settings, require_database_url


def build_settings(**env: str) -> Settings:
    values: dict[str, Any] = {"_env_file": None}
    for name, value in env.items():
        assert value != ""
        values[name] = value
    return Settings(**values)


def test_mvp_settings_have_specification_defaults() -> None:
    settings = build_settings()

    assert settings.max_upload_bytes == 26_214_400
    assert settings.business_timezone == "Asia/Bangkok"
    assert settings.ingestion_pipeline_version == "mvp-1"
    assert settings.chunk_max_tokens == 500
    assert settings.chunk_overlap_tokens == 0
    assert settings.tokenizer_encoding == "cl100k_base"
    assert settings.thai_tokenizer_engine == "newmm"
    assert settings.embedding_dimensions == 3072
    assert settings.embedding_batch_size == 32
    assert settings.search_candidate_limit == 50
    assert settings.search_rerank_min_score == 2.0
    assert settings.retrieval_result_limit == 20
    assert settings.max_evidence_passages == 8
    assert settings.max_context_tokens == 6000
    assert settings.max_answer_tokens == 800
    assert settings.prompt_version == "rag-v1"
    assert settings.ingest_max_attempts == 5
    assert settings.ingest_retry_base_seconds == 30
    assert settings.ingest_retry_max_seconds == 1800
    assert settings.activation_sweep_seconds == 60
    assert settings.auth_jwks_cache_seconds == 300
    assert settings.auth_principal_claim == "sub"
    assert settings.auth_roles_claim == "roles"
    assert settings.auth_groups_claim == "groups"
    assert settings.auth_department_claim == "department"
    assert settings.search_timeout_seconds == 5.0
    assert settings.search_max_retries == 1
    assert settings.embedding_timeout_seconds == 10.0
    assert settings.embedding_max_retries == 2
    assert settings.llm_timeout_seconds == 20.0
    assert settings.llm_max_retries == 2


def test_settings_read_aksara_prefixed_environment_variables() -> None:
    settings = build_settings(
        AKSARA_MAX_UPLOAD_BYTES="1024",
        AKSARA_BUSINESS_TIMEZONE="UTC",
        AKSARA_CHUNK_MAX_TOKENS="256",
        AKSARA_SEARCH_RERANK_MIN_SCORE="1.5",
        AKSARA_RETRIEVAL_RESULT_LIMIT="7",
        AKSARA_INGEST_MAX_ATTEMPTS="3",
        AKSARA_SEARCH_TIMEOUT_SECONDS="2.5",
        AKSARA_AUTH_ROLES_CLAIM="groups",
    )

    assert settings.max_upload_bytes == 1024
    assert settings.business_timezone == "UTC"
    assert settings.chunk_max_tokens == 256
    assert settings.search_rerank_min_score == 1.5
    assert settings.retrieval_result_limit == 7
    assert settings.ingest_max_attempts == 3
    assert settings.search_timeout_seconds == 2.5
    assert settings.auth_roles_claim == "groups"


@pytest.mark.parametrize(
    ("env_name", "value"),
    [
        ("AKSARA_MAX_UPLOAD_BYTES", "0"),
        ("AKSARA_CHUNK_MAX_TOKENS", "0"),
        ("AKSARA_EMBEDDING_DIMENSIONS", "-1"),
        ("AKSARA_EMBEDDING_BATCH_SIZE", "0"),
        ("AKSARA_SEARCH_CANDIDATE_LIMIT", "0"),
        ("AKSARA_MAX_EVIDENCE_PASSAGES", "0"),
        ("AKSARA_MAX_CONTEXT_TOKENS", "0"),
        ("AKSARA_MAX_ANSWER_TOKENS", "0"),
        ("AKSARA_INGEST_MAX_ATTEMPTS", "0"),
        ("AKSARA_INGEST_RETRY_BASE_SECONDS", "0"),
        ("AKSARA_INGEST_RETRY_MAX_SECONDS", "0"),
        ("AKSARA_ACTIVATION_SWEEP_SECONDS", "0"),
        ("AKSARA_AUTH_JWKS_CACHE_SECONDS", "0"),
    ],
)
def test_positive_settings_reject_non_positive_values(env_name: str, value: str) -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(**{env_name: value})
    assert env_name in str(error.value)


@pytest.mark.parametrize("value", ["0", "101", "-1"])
def test_retrieval_result_limit_is_bounded(value: str) -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(AKSARA_RETRIEVAL_RESULT_LIMIT=value)
    assert "AKSARA_RETRIEVAL_RESULT_LIMIT" in str(error.value)


@pytest.mark.parametrize("value", ["-0.1", "4.1"])
def test_rerank_min_score_is_bounded(value: str) -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(AKSARA_SEARCH_RERANK_MIN_SCORE=value)
    assert "AKSARA_SEARCH_RERANK_MIN_SCORE" in str(error.value)


@pytest.mark.parametrize(
    ("env_name", "value"),
    [
        ("AKSARA_SEARCH_TIMEOUT_SECONDS", "0"),
        ("AKSARA_SEARCH_TIMEOUT_SECONDS", "-1"),
        ("AKSARA_EMBEDDING_TIMEOUT_SECONDS", "0"),
        ("AKSARA_LLM_TIMEOUT_SECONDS", "-1"),
    ],
)
def test_timeouts_must_be_positive(env_name: str, value: str) -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(**{env_name: value})
    assert env_name in str(error.value)


@pytest.mark.parametrize(
    ("env_name", "value"),
    [
        ("AKSARA_SEARCH_MAX_RETRIES", "-1"),
        ("AKSARA_EMBEDDING_MAX_RETRIES", "-1"),
        ("AKSARA_LLM_MAX_RETRIES", "-1"),
    ],
)
def test_retry_budgets_must_be_non_negative(env_name: str, value: str) -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(**{env_name: value})
    assert env_name in str(error.value)


@pytest.mark.parametrize(
    ("env_name", "value"),
    [
        ("AKSARA_SEARCH_CANDIDATE_LIMIT", "1001"),
        ("AKSARA_SEARCH_MAX_RETRIES", "11"),
        ("AKSARA_EMBEDDING_MAX_RETRIES", "11"),
        ("AKSARA_LLM_MAX_RETRIES", "11"),
    ],
)
def test_bounded_settings_reject_values_above_upper_bounds(env_name: str, value: str) -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(**{env_name: value})
    assert env_name in str(error.value)


def test_business_timezone_must_be_iana_name() -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(AKSARA_BUSINESS_TIMEZONE="not-a-timezone")
    assert "AKSARA_BUSINESS_TIMEZONE" in str(error.value)


@pytest.mark.parametrize(
    "env_name",
    [
        "AKSARA_INGESTION_PIPELINE_VERSION",
        "AKSARA_TOKENIZER_ENCODING",
        "AKSARA_THAI_TOKENIZER_ENGINE",
        "AKSARA_PROMPT_VERSION",
        "AKSARA_AUTH_PRINCIPAL_CLAIM",
        "AKSARA_AUTH_ROLES_CLAIM",
        "AKSARA_AUTH_GROUPS_CLAIM",
        "AKSARA_AUTH_DEPARTMENT_CLAIM",
    ],
)
def test_named_settings_must_not_be_empty(env_name: str) -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(**{env_name: "   "})
    assert env_name in str(error.value)


def test_named_settings_strip_surrounding_whitespace() -> None:
    settings = build_settings(
        AKSARA_TOKENIZER_ENCODING="  cl100k_base  ",
        AKSARA_THAI_TOKENIZER_ENGINE=" newmm ",
    )

    assert settings.tokenizer_encoding == "cl100k_base"
    assert settings.thai_tokenizer_engine == "newmm"


def test_chunk_overlap_must_stay_below_chunk_max_tokens() -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(AKSARA_CHUNK_MAX_TOKENS="100", AKSARA_CHUNK_OVERLAP_TOKENS="100")
    assert "AKSARA_CHUNK_OVERLAP_TOKENS" in str(error.value)


def test_ingest_retry_cap_must_not_precede_base() -> None:
    with pytest.raises(ValidationError) as error:
        build_settings(
            AKSARA_INGEST_RETRY_BASE_SECONDS="60",
            AKSARA_INGEST_RETRY_MAX_SECONDS="30",
        )
    assert "AKSARA_INGEST_RETRY_MAX_SECONDS" in str(error.value)


def test_require_database_url_names_the_missing_setting() -> None:
    settings = build_settings()
    with pytest.raises(ConfigurationError) as error:
        require_database_url(settings)
    assert error.value.setting == "DATABASE_URL"


def test_require_database_url_rejects_blank_value() -> None:
    settings = Settings(_env_file=None, database_url="   ")
    with pytest.raises(ConfigurationError) as error:
        require_database_url(settings)
    assert error.value.setting == "DATABASE_URL"
