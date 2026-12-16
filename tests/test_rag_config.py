import pytest
from pydantic import ValidationError

from aksara.config import Settings
from aksara.generation.config import RagConfig
from aksara.generation.prompts import PROMPT_VERSION


def test_rag_settings_defaults_map_to_orchestration_config() -> None:
    settings = Settings(_env_file=None, app_env="test")

    config = RagConfig.from_settings(settings)

    assert config.max_evidence_passages == 8
    assert config.max_context_tokens == 6000
    assert config.max_answer_tokens == 800
    assert config.retrieval_result_limit == 20
    assert config.prompt_version == PROMPT_VERSION
    assert config.llm_timeout_seconds == 20.0
    assert config.llm_max_retries == 2
    assert config.business_timezone == "Asia/Bangkok"
    assert config.fallback_model_id == "azure-openai/chat"


def test_rag_settings_read_aksara_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AKSARA_MAX_EVIDENCE_PASSAGES", "3")
    monkeypatch.setenv("AKSARA_MAX_CONTEXT_TOKENS", "1200")
    monkeypatch.setenv("AKSARA_MAX_ANSWER_TOKENS", "250")
    monkeypatch.setenv("AKSARA_RETRIEVAL_RESULT_LIMIT", "5")
    monkeypatch.setenv("AKSARA_LLM_TIMEOUT_SECONDS", "4.5")
    monkeypatch.setenv("AKSARA_LLM_MAX_RETRIES", "1")
    monkeypatch.setenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "chat-prod")

    settings = Settings(_env_file=None, app_env="test")
    config = RagConfig.from_settings(settings)

    assert config.max_evidence_passages == 3
    assert config.max_context_tokens == 1200
    assert config.max_answer_tokens == 250
    assert config.retrieval_result_limit == 5
    assert config.llm_timeout_seconds == 4.5
    assert config.llm_max_retries == 1
    assert config.fallback_model_id == "azure-openai/chat-prod"


def test_rag_config_rejects_invalid_values() -> None:
    with pytest.raises(ValueError, match="max_evidence_passages"):
        RagConfig(max_evidence_passages=0)
    with pytest.raises(ValueError, match="retrieval_result_limit"):
        RagConfig(retrieval_result_limit=101)
    with pytest.raises(ValueError, match="prompt_version"):
        RagConfig(prompt_version="rag-v2")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="test", aksara_business_timezone="Invalid/Zone")
