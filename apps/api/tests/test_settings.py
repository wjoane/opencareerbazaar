import pytest
from app.core.config import Settings


def test_discovery_interval_settings_defaults():
    s = Settings()
    assert s.discovery_full_interval_minutes == 1440
    assert s.discovery_incremental_interval_minutes == 60


def test_scrape_settings_defaults():
    s = Settings()
    assert s.scrape_spool_bucket == "opencareerbazaar-spool"
    assert s.scrape_spool_prefix == "spool"
    assert s.scrape_spool_ttl_seconds == 86_400
    assert s.scrape_dispatch_interval_seconds == 10
    assert s.scrape_dispatch_batch_size == 50
    assert s.scrape_job_max_attempts == 5
    assert s.scrape_lease_seconds == 600
    assert s.scrape_retry_backoff_base_seconds == 60
    assert s.scrape_retry_backoff_cap_seconds == 3600
    assert s.scrape_spool_root == "data/raw/spool"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://a.test", ["http://a.test"]),
        ("http://a.test, http://b.test", ["http://a.test", "http://b.test"]),
        ('["http://a.test", "http://b.test"]', ["http://a.test", "http://b.test"]),
    ],
)
def test_cors_origins_accept_commas_and_json(monkeypatch, value: str, expected: list[str]) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", value)
    assert Settings(_env_file=None).cors_allowed_origins == expected
