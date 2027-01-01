import json
from datetime import datetime, timezone
from pathlib import Path

from opencareerbazaar_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    SourceTrace,
)
from opencareerbazaar_ingestion.storage.filesystem import FilesystemArtifactStore


def _result(external_id: str = "abc123") -> RawScrapeResult:
    return RawScrapeResult(
        portal_id="demo",
        listing_url="https://example.com/jobs/abc123",
        canonical_url="https://example.com/jobs/abc123",
        external_id=external_id,
        driver="json_api",
        fetched_at=datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc),
        http=HttpEnvelope(status_code=200, final_url="https://example.com/jobs/abc123"),
        content_hash="sha256:0" * 1,
        raw={"title": "Engineer"},
        source_trace=SourceTrace(paths={"title": "text"}, partial=False),
    )


def test_put_writes_partitioned_path(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path, snapshot_id_factory=lambda: "snap-1")
    snapshot = store.put(_result())
    assert snapshot.storage_key == "demo/2026/05/14/abc123/snap-1.json"
    path = tmp_path / snapshot.storage_key
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["raw"] == {"title": "Engineer"}


def test_get_round_trips(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path, snapshot_id_factory=lambda: "snap-1")
    snapshot = store.put(_result())
    loaded = store.get(snapshot.storage_key)
    assert loaded.external_id == "abc123"
    assert loaded.raw == {"title": "Engineer"}


def test_get_loads_legacy_envelope_without_canonical_url(tmp_path: Path) -> None:
    """Envelopes written before ``canonical_url`` was added must still load.

    The artifact store has ``schema_version: 1`` envelopes on disk from
    earlier iterations. Making the new field strictly required would
    have made every old artifact unreadable; the contract's
    pre-validator backfills ``canonical_url`` from ``listing_url`` for
    legacy inputs. This test pins that behaviour against the real
    filesystem path.
    """

    store = FilesystemArtifactStore(tmp_path, snapshot_id_factory=lambda: "snap-1")
    legacy_envelope = {
        "schema_version": 1,
        "portal_id": "demo",
        "listing_url": "https://example.com/jobs/legacy",
        "external_id": "legacy",
        "driver": "json_api",
        "fetched_at": "2026-05-14T12:00:00+00:00",
        "http": {"status_code": 200, "final_url": "https://example.com/jobs/legacy"},
        "content_hash": "sha256:0",
        "raw": {"title": "Legacy"},
        "source_trace": {"paths": {"title": "text"}, "partial": False},
    }
    key = "demo/2026/05/14/legacy/snap-legacy.json"
    target = tmp_path / key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(legacy_envelope), encoding="utf-8")

    loaded = store.get(key)
    # Field is populated from listing_url so the in-memory model stays
    # consistent regardless of on-disk vintage.
    assert loaded.canonical_url == "https://example.com/jobs/legacy"
    assert loaded.external_id == "legacy"


def test_unsafe_external_id_is_sanitized(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path, snapshot_id_factory=lambda: "snap-1")
    snapshot = store.put(_result(external_id="../../etc/passwd"))
    # No traversal characters end up in the key.
    assert ".." not in snapshot.storage_key
    # The resolved on-disk path remains a child of the store root.
    written = (tmp_path / snapshot.storage_key).resolve()
    assert tmp_path.resolve() in written.parents


def _result_with_portal(portal_id: str) -> RawScrapeResult:
    return RawScrapeResult(
        portal_id=portal_id,
        listing_url="https://example.com/jobs/abc123",
        canonical_url="https://example.com/jobs/abc123",
        external_id="abc123",
        driver="json_api",
        fetched_at=datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc),
        http=HttpEnvelope(status_code=200, final_url="https://example.com/jobs/abc123"),
        content_hash="sha256:0" * 1,
        raw={"title": "Engineer"},
        source_trace=SourceTrace(paths={"title": "text"}, partial=False),
    )


def test_put_rejects_traversal_portal_id(tmp_path: Path) -> None:
    """portal_id is the first path segment — must not escape the root."""

    import pytest

    store = FilesystemArtifactStore(tmp_path, snapshot_id_factory=lambda: "snap-1")
    with pytest.raises(ValueError):
        store.put(_result_with_portal("../../etc"))
    with pytest.raises(ValueError):
        store.put(_result_with_portal("a/b"))


def test_get_rejects_traversal_key(tmp_path: Path) -> None:
    """get() must refuse keys that resolve outside the artifact root."""

    import pytest

    # Create a sibling file outside the store root to attempt to read.
    outside = tmp_path.parent / "secret.json"
    outside.write_text('{"x": 1}', encoding="utf-8")
    store_root = tmp_path / "store"
    store_root.mkdir()
    store = FilesystemArtifactStore(store_root)
    with pytest.raises(ValueError):
        store.get("../secret.json")
    with pytest.raises(ValueError):
        store.get("/etc/passwd")
