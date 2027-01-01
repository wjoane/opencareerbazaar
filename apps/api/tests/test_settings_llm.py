from app.core.config import Settings


def test_llm_settings_defaults(monkeypatch):
    # Clear any values the container injects via .env so we assert the code defaults.
    for var in [
        "LITELLM_BASE_URL",
        "LITELLM_MASTER_KEY",
        "DEFAULT_CHAT_MODEL",
        "LLM_COMPLETION_TIMEOUT_SECONDS",
    ]:
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.litellm_base_url == "http://litellm:4000"
    assert s.default_chat_model == "free-llm-pool"
    assert s.llm_completion_timeout_seconds == 30.0
    assert s.litellm_master_key is None
