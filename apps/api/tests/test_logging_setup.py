from app.core.logging_setup import setup_logging
from opencareerbazaar_shared.logging import get_logger


def test_setup_logging_writes_to_configured_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DEDUPLICATION_LEVEL", "DEBUG")
    setup_logging(log_dir=tmp_path, level="INFO")
    get_logger("deduplication", "general").debug("hi")
    assert (tmp_path / "deduplication" / "general").exists()
