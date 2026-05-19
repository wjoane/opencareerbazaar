"""Shared fixtures for the API test suite."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Make ``import app.*`` work when pytest is invoked from the repo root.
# The Docker image installs the package; here we add the apps/api dir to
# ``sys.path`` so local pytest runs do not require ``pip install -e``.
_APPS_API = Path(__file__).resolve().parent.parent
if str(_APPS_API) not in sys.path:
    sys.path.insert(0, str(_APPS_API))


@pytest.fixture(autouse=True)
def _stub_dedup_delay(monkeypatch):
    """Prevent Celery broker connection during unit tests.

    Tests that exercise the dedup task directly call
    ``deduplicate_version_callable``; the Celery ``delay`` hop is a
    broker concern that belongs in integration tests only.
    """
    import app.workers.dedup_tasks as dedup_mod

    monkeypatch.setattr(dedup_mod.deduplicate_version, "delay", MagicMock())
