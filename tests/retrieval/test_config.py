import pytest
from pydantic import ValidationError

from aksara.config import Settings
from aksara.retrieval.config import RetrievalConfig


def test_settings_read_retrieval_environment_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AKSARA_BUSINESS_TIMEZONE", "Asia/Bangkok")
    monkeypatch.setenv("AKSARA_THAI_TOKENIZER_ENGINE", "newmm")
    monkeypatch.setenv("AKSARA_EMBEDDING_DIMENSIONS", "1536")
    monkeypatch.setenv("AKSARA_SEARCH_CANDIDATE_LIMIT", "40")
    monkeypatch.setenv("AKSARA_SEARCH_RERANK_MIN_SCORE", "2.5")
    monkeypatch.setenv("AKSARA_RETRIEVAL_RESULT_LIMIT", "10")
    monkeypatch.setenv("AKSARA_SEARCH_TIMEOUT_SECONDS", "3.5")
    monkeypatch.setenv("AKSARA_SEARCH_MAX_RETRIES", "2")
    monkeypatch.setenv("AKSARA_EMBEDDING_TIMEOUT_SECONDS", "8")
    monkeypatch.setenv("AKSARA_EMBEDDING_MAX_RETRIES", "1")
    monkeypatch.setenv("AZURE_SEARCH_INDEX_NAME", "aksara-test-chunks")

    settings = Settings(_env_file=None)
    config = RetrievalConfig.from_settings(settings)

    assert config.business_timezone == "Asia/Bangkok"
    assert config.thai_tokenizer_engine == "newmm"
    assert config.embedding_dimensions == 1536
    assert config.search_candidate_limit == 40
    assert config.search_rerank_min_score == 2.5
    assert config.retrieval_result_limit == 10
    assert config.search_timeout_seconds == 3.5
    assert config.search_max_retries == 2
    assert config.embedding_timeout_seconds == 8.0
    assert config.embedding_max_retries == 1
    assert config.index_name == "aksara-test-chunks"


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("AKSARA_BUSINESS_TIMEZONE", "Not/A_Timezone"),
        ("AKSARA_THAI_TOKENIZER_ENGINE", "   "),
        ("AKSARA_EMBEDDING_DIMENSIONS", "0"),
        ("AKSARA_SEARCH_CANDIDATE_LIMIT", "0"),
        ("AKSARA_SEARCH_RERANK_MIN_SCORE", "4.1"),
        ("AKSARA_RETRIEVAL_RESULT_LIMIT", "101"),
        ("AKSARA_SEARCH_TIMEOUT_SECONDS", "0"),
        ("AKSARA_SEARCH_MAX_RETRIES", "-1"),
    ],
)
def test_invalid_retrieval_settings_fail_validation(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_retrieval_config_validates_direct_construction() -> None:
    with pytest.raises(ValueError, match="AKSARA_SEARCH_RERANK_MIN_SCORE"):
        RetrievalConfig(search_rerank_min_score=5.0)
    with pytest.raises(ValueError, match="AKSARA_BUSINESS_TIMEZONE"):
        RetrievalConfig(business_timezone="Invalid/Zone")
