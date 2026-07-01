"""Unit tests for ``app.scripts.full_scan``.

Tests cover portal selection, empty-selection failure, and per-portal
failure handling by stubbing ``run_portal_full_discovery`` so no Celery
broker, worker, or ATS network access is required.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.scripts import full_scan


@dataclass
class _StubPortal:
    id: str
    enabled: bool = True


class _StubDoc:
    def __init__(self, portals):
        self.portals = list(portals)

    def enabled_portals(self):
        return [p for p in self.portals if p.enabled]


def _patch_doc(monkeypatch, portals):
    monkeypatch.setattr(full_scan, "load_portal_config", lambda _p: _StubDoc(portals))


def test_unknown_portal_returns_2(monkeypatch):
    _patch_doc(monkeypatch, [_StubPortal("real-portal")])
    code = full_scan.main(["--config", "x.yml", "--portal", "nope"])
    assert code == 2


def test_empty_selection_returns_2(monkeypatch):
    """No enabled portals must not silently no-op."""
    _patch_doc(monkeypatch, [_StubPortal("a", enabled=False)])
    code = full_scan.main(["--config", "x.yml"])
    assert code == 2


def test_happy_path_runs_each_portal_sequentially(monkeypatch):
    portals = [_StubPortal("portal-a"), _StubPortal("portal-b")]
    calls: list[str] = []
    _patch_doc(monkeypatch, portals)
    monkeypatch.setattr(
        full_scan, "run_portal_full_discovery", lambda portal_id: calls.append(portal_id)
    )

    code = full_scan.main(["--config", "x.yml"])

    assert code == 0
    assert calls == ["portal-a", "portal-b"]


def test_portal_filter_restricts_runs(monkeypatch):
    portals = [_StubPortal("a"), _StubPortal("b"), _StubPortal("c")]
    calls: list[str] = []
    _patch_doc(monkeypatch, portals)
    monkeypatch.setattr(
        full_scan, "run_portal_full_discovery", lambda portal_id: calls.append(portal_id)
    )

    code = full_scan.main(["--config", "x.yml", "--portal", "b"])

    assert code == 0
    assert calls == ["b"]


def test_log_level_defaults_from_env(monkeypatch):
    """A full scan is a long, mostly-silent run; LOG_LEVEL must reach it by
    default (as it does for the sibling demo scripts) or per-page progress
    logs are silently dropped and the run looks stalled."""
    monkeypatch.setenv("LOG_LEVEL", "TRACE")
    args = full_scan._parse_args(["--config", "x.yml"])
    assert args.log_level == "TRACE"


def test_log_level_flag_overrides_env(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "TRACE")
    args = full_scan._parse_args(["--config", "x.yml", "--log-level", "WARN"])
    assert args.log_level == "WARN"


def test_one_portal_failing_does_not_stop_the_others(monkeypatch):
    """A raised exception is logged and counted, but the loop keeps going."""
    portals = [_StubPortal("a"), _StubPortal("b"), _StubPortal("c")]
    calls: list[str] = []

    def _stub(portal_id):
        calls.append(portal_id)
        if portal_id == "b":
            raise RuntimeError("boom")

    _patch_doc(monkeypatch, portals)
    monkeypatch.setattr(full_scan, "run_portal_full_discovery", _stub)

    code = full_scan.main(["--config", "x.yml"])

    assert code == 1
    assert calls == ["a", "b", "c"]
