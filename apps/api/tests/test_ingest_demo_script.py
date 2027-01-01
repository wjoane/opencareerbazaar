"""Unit tests for ``app.scripts.ingest_demo``.

Tests cover portal selection, empty-selection failure, and summary
serialization by stubbing ``run_demo`` and the infrastructure constructors
so no Postgres, MinIO, or Redis is required.
"""

from __future__ import annotations

import json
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


def _patch_doc(monkeypatch, portals):
    monkeypatch.setattr(ingest_demo, "load_portal_config", lambda _p: _StubDoc(portals))


def _patch_infra(monkeypatch):
    """Stub out the four infrastructure constructors called in main()."""
    monkeypatch.setattr(ingest_demo, "get_session_factory", lambda: object())
    monkeypatch.setattr(ingest_demo, "HttpxClient", lambda **kw: object())
    monkeypatch.setattr(ingest_demo, "build_raw_artifact_store", lambda: object())
    monkeypatch.setattr(ingest_demo, "build_spool_store", lambda: object())


def _make_run_demo_stub(completed_by_portal: dict[str, int]):
    """Return a run_demo stub and the list of recorded call metadata."""
    calls: list[dict] = []

    def _stub(portal, *, mode, session_factory, http, store, spool, policy_factory=None):
        completed = completed_by_portal.get(portal.id, 0)
        calls.append({"portal_id": portal.id, "mode": mode})
        return {
            "portal_id": portal.id,
            "mode": mode,
            "status": "completed",
            "run_id": "00000000-0000-0000-0000-000000000001",
            "enqueued": completed,
            "completed": completed,
            "failed": 0,
        }

    return _stub, calls


def test_unknown_portal_returns_2(monkeypatch, tmp_path):
    _patch_doc(monkeypatch, [_StubPortal("real-portal")])
    code = ingest_demo.main(["--config", "x.yml", "--portal", "nope", "--out", str(tmp_path)])
    assert code == 2


def test_empty_selection_returns_2(monkeypatch, tmp_path):
    """No enabled portals must not silently no-op."""
    _patch_doc(monkeypatch, [_StubPortal("a", enabled=False)])
    code = ingest_demo.main(["--config", "x.yml", "--out", str(tmp_path)])
    assert code == 2


def test_happy_path_returns_0_and_writes_summary(monkeypatch, tmp_path):
    portals = [_StubPortal("portal-a"), _StubPortal("portal-b")]
    stub, calls = _make_run_demo_stub({"portal-a": 3, "portal-b": 5})
    _patch_doc(monkeypatch, portals)
    _patch_infra(monkeypatch)
    monkeypatch.setattr(ingest_demo, "run_demo", stub)

    code = ingest_demo.main(["--config", "x.yml", "--out", str(tmp_path)])

    assert code == 0
    assert [c["portal_id"] for c in calls] == ["portal-a", "portal-b"]

    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_portals"] == ["portal-a", "portal-b"]
    assert summary["total_completed"] == 8
    assert summary["mode"] == "incremental"
    by_portal = {r["portal_id"]: r["completed"] for r in summary["runs"]}
    assert by_portal == {"portal-a": 3, "portal-b": 5}


def test_portal_filter_restricts_runs(monkeypatch, tmp_path):
    portals = [_StubPortal("a"), _StubPortal("b"), _StubPortal("c")]
    stub, calls = _make_run_demo_stub({"a": 1, "b": 1, "c": 1})
    _patch_doc(monkeypatch, portals)
    _patch_infra(monkeypatch)
    monkeypatch.setattr(ingest_demo, "run_demo", stub)

    code = ingest_demo.main(["--config", "x.yml", "--portal", "b", "--out", str(tmp_path)])

    assert code == 0
    assert [c["portal_id"] for c in calls] == ["b"]


def test_zero_scrape_across_all_portals_returns_1(monkeypatch, tmp_path):
    """When every selected portal completes zero listings, exit 1."""
    portals = [_StubPortal("a"), _StubPortal("b")]
    stub, _ = _make_run_demo_stub({"a": 0, "b": 0})
    _patch_doc(monkeypatch, portals)
    _patch_infra(monkeypatch)
    monkeypatch.setattr(ingest_demo, "run_demo", stub)

    code = ingest_demo.main(["--config", "x.yml", "--out", str(tmp_path)])

    assert code == 1
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["total_completed"] == 0


def test_always_runs_incremental_mode(monkeypatch, tmp_path):
    """Demo runs never use full mode: full sweeps now paginate unbounded."""
    portals = [_StubPortal("a")]
    stub, calls = _make_run_demo_stub({"a": 2})
    _patch_doc(monkeypatch, portals)
    _patch_infra(monkeypatch)
    monkeypatch.setattr(ingest_demo, "run_demo", stub)

    code = ingest_demo.main(["--config", "x.yml", "--out", str(tmp_path)])

    assert code == 0
    assert calls[0]["mode"] == "incremental"


def test_default_output_root_uses_data_processed_when_no_container(monkeypatch):
    """Without ``/data`` mounted, fall back to ``data/processed/ingestion``."""
    monkeypatch.setattr(Path, "is_dir", lambda self: False)
    out = ingest_demo._default_output_root()
    assert out == Path("data") / "processed" / "ingestion"
