"""Unit tests for Celery-wrapped ingestion tasks.

Focuses on behaviours the task layer adds on top of the M7 services —
chiefly the safety guards needed for the scheduler ticks that run every
hour (incremental) and day (full) in the dev compose stack.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.core.config import settings
from app.workers import ingestion_tasks
from app.workers.celery_app import full_scan_check_minutes
from app.workers.ingestion_tasks import (
    dispatch_due_full_scans,
    dispatch_due_incremental_scans,
)


def test_dispatch_full_no_ops_when_portals_config_missing(
    tmp_path: Path, monkeypatch
) -> None:
    missing = tmp_path / "does-not-exist.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(missing))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    result = dispatch_due_full_scans()
    assert result == {"due": 0, "dispatched": [], "reason": "config_missing"}


def test_dispatch_incremental_no_ops_when_portals_config_missing(
    tmp_path: Path, monkeypatch
) -> None:
    missing = tmp_path / "does-not-exist.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(missing))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    result = dispatch_due_incremental_scans()
    assert result == {"due": 0, "dispatched": [], "reason": "config_missing"}


def test_dispatch_warns_once_per_missing_path(
    tmp_path: Path, monkeypatch
) -> None:
    """Missing config emits one warning per distinct path regardless of how many ticks fire."""
    missing_a = tmp_path / "a.yml"
    missing_b = tmp_path / "b.yml"
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    with patch.object(ingestion_tasks, "logger") as logger_mock:
        monkeypatch.setattr(settings, "portals_config_path", str(missing_a))
        dispatch_due_full_scans()
        dispatch_due_full_scans()
        dispatch_due_incremental_scans()
        assert logger_mock.warn.call_count == 1

        monkeypatch.setattr(settings, "portals_config_path", str(missing_b))
        dispatch_due_full_scans()
        dispatch_due_incremental_scans()
        assert logger_mock.warn.call_count == 2

        warned_paths = {
            call.kwargs.get("portals_config_path")
            for call in logger_mock.warn.call_args_list
        }
        assert warned_paths == {str(missing_a), str(missing_b)}


def test_dispatch_rewarns_when_path_disappears_again(
    tmp_path: Path, monkeypatch
) -> None:
    """missing → exists → missing should warn twice for the same path."""
    path = tmp_path / "portals.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(path))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    class _StubDoc:
        def enabled_portals(self):
            return []

    class _StubService:
        def find_due_portal_ids(self, _portals, _mode):
            return []

    monkeypatch.setattr(ingestion_tasks, "load_portal_config", lambda _p: _StubDoc())
    monkeypatch.setattr(ingestion_tasks, "build_scheduler_service", lambda: _StubService())

    with patch.object(ingestion_tasks, "logger") as logger_mock:
        dispatch_due_full_scans()
        dispatch_due_full_scans()
        assert logger_mock.warn.call_count == 1
        assert str(path) in ingestion_tasks._missing_portals_paths_warned

        path.write_text("version: 1\nportals: []\n")
        result = dispatch_due_full_scans()
        assert result.get("reason") != "config_missing"
        assert str(path) not in ingestion_tasks._missing_portals_paths_warned
        assert logger_mock.warn.call_count == 1

        path.unlink()
        dispatch_due_full_scans()
        dispatch_due_full_scans()
        assert logger_mock.warn.call_count == 2


def test_dispatch_full_calls_full_discovery_for_due_portals(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "portals.yml"
    path.write_text("version: 1\nportals: []\n")
    monkeypatch.setattr(settings, "portals_config_path", str(path))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    class _StubDoc:
        def enabled_portals(self):
            return []

    class _StubService:
        def find_due_portal_ids(self, _portals, _mode):
            return ["portal-a", "portal-b"]

    mock_send = MagicMock()
    mock_send.return_value.id = "task-1"

    monkeypatch.setattr(ingestion_tasks, "load_portal_config", lambda _p: _StubDoc())
    monkeypatch.setattr(ingestion_tasks, "build_scheduler_service", lambda: _StubService())
    monkeypatch.setattr(ingestion_tasks.run_portal_full_discovery, "apply_async", mock_send)

    result = dispatch_due_full_scans()

    assert result["due"] == 2
    assert len(result["dispatched"]) == 2
    assert mock_send.call_count == 2
    mock_send.assert_any_call(
        args=("portal-a",), expires=full_scan_check_minutes * 60
    )
    mock_send.assert_any_call(
        args=("portal-b",), expires=full_scan_check_minutes * 60
    )


def test_dispatch_incremental_calls_incremental_discovery_for_due_portals(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "portals.yml"
    path.write_text("version: 1\nportals: []\n")
    monkeypatch.setattr(settings, "portals_config_path", str(path))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    class _StubDoc:
        def enabled_portals(self):
            return []

    class _StubService:
        def find_due_portal_ids(self, _portals, _mode):
            return ["portal-a"]

    mock_send = MagicMock()
    mock_send.return_value.id = "task-1"

    monkeypatch.setattr(ingestion_tasks, "load_portal_config", lambda _p: _StubDoc())
    monkeypatch.setattr(ingestion_tasks, "build_scheduler_service", lambda: _StubService())
    monkeypatch.setattr(ingestion_tasks.run_portal_incremental_discovery, "apply_async", mock_send)

    result = dispatch_due_incremental_scans()

    assert result["due"] == 1
    assert len(result["dispatched"]) == 1
    mock_send.assert_called_once_with(
        args=("portal-a",), expires=settings.discovery_incremental_interval_minutes * 60
    )


def test_run_full_discovery_logs_under_portal_domain(monkeypatch, log_records) -> None:
    """The discovery-complete summary carries a portal id and belongs in its folder.

    ``DiscoveryRunService`` already logs completion per-portal; the task-level
    summary must match and route to ``ingestion/<portal_id>`` rather than
    ``ingestion/general``.
    """
    import uuid as _uuid
    from types import SimpleNamespace

    import app.workers.ingestion_tasks as t

    fake_portal = SimpleNamespace(id="acme-portal")
    monkeypatch.setattr(t, "_find_portal", lambda _pid: fake_portal)

    summary = SimpleNamespace(run_id=_uuid.uuid4(), discovered=3, enqueued=2)

    class _StubDisco:
        def run_for_portal(self, _portal, *, mode):
            return summary

    monkeypatch.setattr(t, "build_discovery_service", lambda: _StubDisco())

    t.run_portal_full_discovery("acme-portal")

    complete = [r for r in log_records if r.message == "discovery complete"]
    assert complete, "expected a 'discovery complete' log line"
    assert all(r.component == "ingestion" and r.domain == "acme-portal" for r in complete)


def test_dispatch_due_scrape_jobs_no_ops_when_config_missing(monkeypatch) -> None:
    import app.workers.ingestion_tasks as t
    monkeypatch.setattr(t.settings, "portals_config_path", "/nonexistent.yml")
    assert t.dispatch_due_scrape_jobs()["reason"] == "config_missing"


def test_dispatch_due_portal_scans_removed() -> None:
    """Guard against accidental re-introduction of the removed task."""
    assert not hasattr(ingestion_tasks, "dispatch_due_portal_scans"), (
        "dispatch_due_portal_scans was removed in M18 and must not be re-added. "
        "Use dispatch_due_full_scans or dispatch_due_incremental_scans instead."
    )


def test_finished_scrape_releases_the_next_one_when_the_portal_is_free(monkeypatch) -> None:
    from app.workers import ingestion_tasks as t

    dispatcher = SimpleNamespace(seconds_until_next_release=lambda _portal: 3.0)
    followed: list[tuple[tuple[str, ...], float]] = []
    monkeypatch.setattr(t, "build_scrape_worker", lambda **_: SimpleNamespace(run_one=lambda *_: None))
    monkeypatch.setattr(t, "_portal_id_for_job", lambda _id: "p")
    monkeypatch.setattr(t, "_find_portal", lambda _pid: SimpleNamespace(id="p"))
    monkeypatch.setattr(t, "build_dispatch_service", lambda **_: dispatcher)
    monkeypatch.setattr(
        t.dispatch_next_scrape_job, "apply_async",
        lambda *, args, countdown: followed.append((args, countdown)),
    )

    t.scrape_listing("00000000-0000-0000-0000-000000000001")

    assert followed == [(("p",), 3.0)]
