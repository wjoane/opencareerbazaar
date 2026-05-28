"""Unit tests for ``app.scripts.ingest_demo``.

The script is a thin wrapper around :class:`IngestionService`. These
tests cover the wrapper's own logic — portal selection, empty-selection
failure, and summary serialization — by stubbing the service factory
and the portal config loader so no Postgres / MinIO is required.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.scripts import ingest_demo


@dataclass
class _StubPortal:
    id: str
    enabled: bool = True


class _StubDoc:
    def __init__(self, portals):
        self.portals = list(portals)

    def enabled_portals(self):
        return [p for p in self.portals if p.enabled]


@dataclass
class _StubSummary:
    portal_id: str
    mode: str = "full"
    status: str = "completed"
    discovered: int = 2
    scraped: int = 2
    partial: int = 0
    failed: int = 0
    run_id: uuid.UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class _StubService:
    """Minimal stand-in for IngestionService.

    Each ``run_full_for_portal`` call records the portal id it was given
    and returns a :class:`_StubSummary` with the per-portal counts the
    test set up via ``self.scraped_by_portal``.
    """

    def __init__(self, scraped_by_portal: dict[str, int]):
        self.scraped_by_portal = scraped_by_portal
        self.full_calls: list[str] = []
        self.incremental_calls: list[str] = []

    def run_full_for_portal(self, portal):
        self.full_calls.append(portal.id)
        scraped = self.scraped_by_portal.get(portal.id, 0)
        return _StubSummary(portal_id=portal.id, scraped=scraped, discovered=scraped)

    def run_incremental_for_portal(self, portal):
        self.incremental_calls.append(portal.id)
        scraped = self.scraped_by_portal.get(portal.id, 0)
        return _StubSummary(
            portal_id=portal.id, mode="incremental",
            scraped=scraped, discovered=scraped,
        )


def _patch_doc(monkeypatch, portals):
    monkeypatch.setattr(ingest_demo, "load_portal_config", lambda _p: _StubDoc(portals))


def _patch_service(monkeypatch, service):
    monkeypatch.setattr(ingest_demo, "build_ingestion_service", lambda: service)


def test_unknown_portal_returns_2(monkeypatch, tmp_path):
    _patch_doc(monkeypatch, [_StubPortal("real-portal")])
    _patch_service(monkeypatch, _StubService({"real-portal": 1}))
    code = ingest_demo.main(
        ["--config", "x.yml", "--portal", "nope", "--out", str(tmp_path)]
    )
    assert code == 2


def test_empty_selection_returns_2(monkeypatch, tmp_path):
    """No enabled portals must not silently no-op."""

    _patch_doc(monkeypatch, [_StubPortal("a", enabled=False)])
    _patch_service(monkeypatch, _StubService({}))
    code = ingest_demo.main(["--config", "x.yml", "--out", str(tmp_path)])
    assert code == 2


def test_happy_path_returns_0_and_writes_summary(monkeypatch, tmp_path):
    portals = [_StubPortal("portal-a"), _StubPortal("portal-b")]
    service = _StubService({"portal-a": 3, "portal-b": 5})
    _patch_doc(monkeypatch, portals)
    _patch_service(monkeypatch, service)

    code = ingest_demo.main(["--config", "x.yml", "--out", str(tmp_path)])

    assert code == 0
    assert service.full_calls == ["portal-a", "portal-b"]

    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_portals"] == ["portal-a", "portal-b"]
    assert summary["total_scraped"] == 8
    assert summary["mode"] == "full"
    by_portal = {r["portal_id"]: r["scraped"] for r in summary["runs"]}
    assert by_portal == {"portal-a": 3, "portal-b": 5}


def test_portal_filter_restricts_runs(monkeypatch, tmp_path):
    portals = [_StubPortal("a"), _StubPortal("b"), _StubPortal("c")]
    service = _StubService({"a": 1, "b": 1, "c": 1})
    _patch_doc(monkeypatch, portals)
    _patch_service(monkeypatch, service)

    code = ingest_demo.main(
        ["--config", "x.yml", "--portal", "b", "--out", str(tmp_path)]
    )

    assert code == 0
    assert service.full_calls == ["b"]


def test_zero_scrape_across_all_portals_returns_1(monkeypatch, tmp_path):
    """When every selected portal scrapes zero listings, exit 1."""

    portals = [_StubPortal("a"), _StubPortal("b")]
    service = _StubService({"a": 0, "b": 0})
    _patch_doc(monkeypatch, portals)
    _patch_service(monkeypatch, service)

    code = ingest_demo.main(["--config", "x.yml", "--out", str(tmp_path)])

    assert code == 1
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["total_scraped"] == 0


def test_incremental_mode_routes_to_incremental_method(monkeypatch, tmp_path):
    portals = [_StubPortal("a")]
    service = _StubService({"a": 2})
    _patch_doc(monkeypatch, portals)
    _patch_service(monkeypatch, service)

    code = ingest_demo.main(
        ["--config", "x.yml", "--mode", "incremental", "--out", str(tmp_path)]
    )

    assert code == 0
    assert service.full_calls == []
    assert service.incremental_calls == ["a"]


def test_default_output_root_uses_data_processed_when_no_container(monkeypatch):
    """Without ``/data`` mounted, fall back to ``data/processed/ingestion``."""

    monkeypatch.setattr(Path, "is_dir", lambda self: False)
    out = ingest_demo._default_output_root()
    assert out == Path("data") / "processed" / "ingestion"
