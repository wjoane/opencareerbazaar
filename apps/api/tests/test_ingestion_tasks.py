"""Unit tests for Celery-wrapped ingestion tasks.

Focuses on behaviours the task layer adds on top of the M7 services —
chiefly the safety guards needed for the scheduler tick that runs every
60 seconds in the dev compose stack.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from app.core.config import settings
from app.workers import ingestion_tasks
from app.workers.ingestion_tasks import dispatch_due_portal_scans


def test_dispatch_no_ops_when_portals_config_missing(
    tmp_path: Path, monkeypatch
) -> None:
    """Missing portals config must not crash-loop the scheduler.

    The compose stack starts Celery beat by default; a freshly copied
    ``.env`` points ``PORTALS_CONFIG_PATH`` at ``config/portals.yml``,
    which is gitignored and absent until an operator authors it. A
    raise-on-missing dispatcher would log a traceback every tick AND
    risk crawling the live portals in ``portals.example.yml`` if a
    template-by-mistake env file is in play. The guard returns a
    structured no-op response and a single warning instead.
    """

    missing = tmp_path / "does-not-exist.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(missing))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    result = dispatch_due_portal_scans()
    assert result == {"due": 0, "dispatched": [], "reason": "config_missing"}


def test_dispatch_warns_once_per_missing_path(
    tmp_path: Path, monkeypatch
) -> None:
    """Celery beat tick is every 60s — log the missing config ONCE.

    Otherwise the worker would emit ``dispatch_due_portal_scans:
    portals config not found`` 1440 times a day until an operator
    authors the file. The set lives at module scope and is keyed by
    path so a config-path *change* still produces one fresh warning.
    """

    missing_a = tmp_path / "a.yml"
    missing_b = tmp_path / "b.yml"
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    with patch.object(ingestion_tasks, "logger") as logger_mock:
        monkeypatch.setattr(settings, "portals_config_path", str(missing_a))
        dispatch_due_portal_scans()
        dispatch_due_portal_scans()
        dispatch_due_portal_scans()
        assert logger_mock.warn.call_count == 1

        # Switching to a different missing path emits one fresh warning.
        monkeypatch.setattr(settings, "portals_config_path", str(missing_b))
        dispatch_due_portal_scans()
        dispatch_due_portal_scans()
        assert logger_mock.warn.call_count == 2

        # The two warnings recorded distinct paths.
        warned_paths = {
            call.kwargs.get("portals_config_path")
            for call in logger_mock.warn.call_args_list
        }
        assert warned_paths == {str(missing_a), str(missing_b)}


def test_dispatch_rewarns_when_path_disappears_again(
    tmp_path: Path, monkeypatch
) -> None:
    """Same path: missing -> exists -> missing should warn twice.

    Operators routinely fix a missing config by writing the file and
    expect the warning to clear; if the file is later removed (e.g.
    an unmounted volume during a deploy) the dispatcher should warn
    again, not stay silent because the path is still in the
    already-warned set.
    """

    path = tmp_path / "portals.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(path))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    def _stub_dependencies() -> None:
        # When the file exists, the dispatcher proceeds to
        # ``load_portal_config`` + ``build_scheduler_service``. Replace
        # both so the test doesn't need a real portals doc / DB.
        monkeypatch.setattr(
            ingestion_tasks, "load_portal_config", lambda _p: _StubDoc()
        )
        monkeypatch.setattr(
            ingestion_tasks, "build_scheduler_service", lambda: _StubService()
        )

    class _StubDoc:
        def enabled_portals(self):
            return []

    class _StubService:
        def find_due_portal_ids(self, _portals):
            return []

    _stub_dependencies()

    with patch.object(ingestion_tasks, "logger") as logger_mock:
        # 1. Missing -> one warning.
        dispatch_due_portal_scans()
        dispatch_due_portal_scans()
        assert logger_mock.warn.call_count == 1
        assert str(path) in ingestion_tasks._missing_portals_paths_warned

        # 2. File now exists -> dispatcher proceeds, set is cleared.
        path.write_text("version: 1\nportals: []\n")
        result = dispatch_due_portal_scans()
        assert result["reason"] != "config_missing" if "reason" in result else True
        assert str(path) not in ingestion_tasks._missing_portals_paths_warned
        assert logger_mock.warn.call_count == 1  # no new warning while present

        # 3. File removed again -> fresh warning fires.
        path.unlink()
        dispatch_due_portal_scans()
        dispatch_due_portal_scans()
        assert logger_mock.warn.call_count == 2


def test_dispatch_due_scrape_jobs_no_ops_when_config_missing(monkeypatch) -> None:
    import app.workers.ingestion_tasks as t
    monkeypatch.setattr(t.settings, "portals_config_path", "/nonexistent.yml")
    assert t.dispatch_due_scrape_jobs()["reason"] == "config_missing"
