from pathlib import Path

from opencareerbazaar_shared.logging.engine import (
    LoggingConfig,
    component_levels_from_env,
    configure_from_env,
)
from opencareerbazaar_shared.logging.levels import LogLevel


def test_component_levels_from_env_parses_per_component():
    env = {"LOG_LEVEL": "INFO", "LOG_INGESTION_LEVEL": "DEBUG", "LOG_API_LEVEL": "warn"}
    levels = component_levels_from_env(env)
    assert levels == {"ingestion": "DEBUG", "api": "warn"}


def test_legacy_api_log_level_is_ignored():
    assert component_levels_from_env({"API_LOG_LEVEL": "info"}) == {}


def test_configure_from_env_defaults(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith("LOG_"):
            monkeypatch.delenv(key, raising=False)
    configure_from_env({})
    cfg = LoggingConfig()
    assert cfg.level is LogLevel.INFO and cfg.log_dir == Path("logs")


def test_resolve_prefers_component_then_global():
    cfg = LoggingConfig(LogLevel.WARN, {"ingestion": LogLevel.DEBUG}, Path("logs"))
    assert cfg.resolve("ingestion") is LogLevel.DEBUG
    assert cfg.resolve("api") is LogLevel.WARN
