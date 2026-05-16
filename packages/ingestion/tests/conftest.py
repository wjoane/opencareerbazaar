"""Shared fixtures for the ingestion package tests."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixed_clock():
    fixed = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    return lambda: fixed


@pytest.fixture
def load_fixture():
    def _load(name: str) -> dict | list:
        return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))

    return _load


@pytest.fixture
def passthrough_policy():
    """Disable the crawler policy (rate limit + robots.txt) for a test.

    The policy is unit-tested in ``test_crawler_policy.py`` and the
    pipeline wiring is pinned in ``test_pipeline_policy.py``. Other
    pipeline tests pre-date the policy and would otherwise see extra
    robots.txt fetches in ``FakeHttpClient.calls`` and unnecessary
    ``time.sleep`` calls between requests.
    """

    return lambda portal, http: http
