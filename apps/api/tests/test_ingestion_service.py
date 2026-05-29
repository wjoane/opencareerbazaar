"""Unit tests for :class:`IngestionService`.

Exercises the service against a fake HTTP client + filesystem artifact
store + in-memory SQLite session. Verifies:

* a full run creates a portal, run, listing refs, snapshots, and
  normalizer jobs in the right counts;
* a re-run with unchanged content does *not* enqueue new normalizer
  jobs (hash-based version detection);
* a re-run with changed content enqueues a fresh normalizer job;
* :meth:`rescrape_listing` returns ``None`` on unchanged content and
  a new snapshot row otherwise;
* :meth:`find_due_portal_ids` produces the expected schedule.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from jobfitengine_ingestion import (
    FakeHttpClient,
    FilesystemArtifactStore,
    load_portal_config,
)

from app.db.base import Base
from app.models import IngestionPortal, IngestionRun, NormalizerJob, SourceListingRef
from app.services.ingestion.service import IngestionService


_PORTAL_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever Test
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/v0/postings/lever?mode=json"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "hostedUrl"
        posted_at_path: "createdAt"
      incremental:
        start_urls: ["/v0/postings/lever?mode=json"]
        interval_minutes: 15
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "hostedUrl"
    scraping:
      driver: json_api
      detail_url_template: "/v0/postings/lever/{external_id}?mode=json"
      fields:
        title: "text"
        company: { literal: "Lever" }
        description_html: "description"
"""


@pytest.fixture
def engine_factory():
    def _make() -> sessionmaker[Session]:
        engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            future=True,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with engine.begin() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys = ON")
        Base.metadata.create_all(engine)
        return sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            future=True,
        )

    return _make


@pytest.fixture
def portal(tmp_path: Path):
    cfg_path = tmp_path / "p.yml"
    cfg_path.write_text(_PORTAL_YAML, encoding="utf-8")
    return load_portal_config(cfg_path, env={}).portals[0]


@pytest.fixture
def lever_board() -> list[dict]:
    return [
        {
            "id": "lvr-1111",
            "text": "Senior Backend Engineer",
            "categories": {"team": "Platform"},
            "description": "<p>Build distributed systems.</p>",
            "hostedUrl": "https://jobs.lever.co/lever/lvr-1111",
            "createdAt": 1700000000000,
        },
        {
            "id": "lvr-2222",
            "text": "Product Designer",
            "categories": {"team": "Design"},
            "description": "<p>Design product surfaces.</p>",
            "hostedUrl": "https://jobs.lever.co/lever/lvr-2222",
            "createdAt": 1700100000000,
        },
    ]


def _fixed_clock(when: datetime):
    return lambda: when


def _wire_http(board: list[dict]) -> FakeHttpClient:
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json", board)
    for item in board:
        http.register_json(
            f"https://api.lever.co/v0/postings/lever/{item['id']}?mode=json", item
        )
    return http


def _passthrough_policy(portal, http):
    return http


def _build_service(
    session_factory,
    http,
    tmp_path,
    when,
    *,
    raw_dir: str = "raw",
    snapshot_id: str = "snap",
):
    store = FilesystemArtifactStore(
        tmp_path / raw_dir, snapshot_id_factory=lambda: snapshot_id
    )
    svc = IngestionService(
        session_factory=session_factory,
        http=http,
        store=store,
        clock=_fixed_clock(when),
        # Disable rate-limit / robots policy for tests — same intent as
        # the package's passthrough_policy conftest fixture.
        policy_factory=_passthrough_policy,
    )
    return svc, store


def test_full_run_persists_state(
    tmp_path: Path,
    engine_factory,
    portal,
    lever_board,
) -> None:
    session_factory = engine_factory()
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    http = _wire_http(lever_board)
    svc, _ = _build_service(session_factory, http, tmp_path, when)

    summary = svc.run_full_for_portal(portal)

    assert summary.portal_id == "lever-test"
    assert summary.mode == "full"
    assert summary.status == "completed"
    assert summary.discovered == 2
    assert summary.scraped == 2
    assert summary.partial == 0
    assert summary.failed == 0

    with session_factory() as session:
        portal_row = session.execute(select(IngestionPortal)).scalar_one()
        assert portal_row.portal_id == "lever-test"
        runs = session.execute(select(IngestionRun)).scalars().all()
        assert len(runs) == 1
        assert runs[0].status == "completed"
        listings = session.execute(select(SourceListingRef)).scalars().all()
        assert {ref.external_id for ref in listings} == {"lvr-1111", "lvr-2222"}
        normalizer_jobs = (
            session.execute(select(NormalizerJob)).scalars().all()
        )
        assert len(normalizer_jobs) == 2


def test_unchanged_rerun_does_not_enqueue_normalizer(
    tmp_path: Path,
    engine_factory,
    portal,
    lever_board,
) -> None:
    session_factory = engine_factory()
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    http = _wire_http(lever_board)
    svc, _ = _build_service(session_factory, http, tmp_path, when)

    svc.run_full_for_portal(portal)
    svc.run_full_for_portal(portal)

    with session_factory() as session:
        normalizer_jobs = (
            session.execute(select(NormalizerJob)).scalars().all()
        )
    # Content hash unchanged on the second run -> no new normalizer jobs.
    assert len(normalizer_jobs) == 2


def test_changed_rerun_enqueues_normalizer(
    tmp_path: Path,
    engine_factory,
    portal,
    lever_board,
) -> None:
    session_factory = engine_factory()
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    http = _wire_http(lever_board)
    svc, _ = _build_service(session_factory, http, tmp_path, when)

    svc.run_full_for_portal(portal)
    # Mutate the second listing's content so its hash changes.
    lever_board[1]["description"] = "<p>Design *new* surfaces.</p>"
    http2 = _wire_http(lever_board)
    svc2, _ = _build_service(session_factory, http2, tmp_path, when)
    svc2.run_full_for_portal(portal)

    with session_factory() as session:
        normalizer_jobs = (
            session.execute(select(NormalizerJob)).scalars().all()
        )
        assert len(normalizer_jobs) == 3  # 2 initial + 1 for the changed listing
        # The listing whose content changed has a refreshed
        # latest_content_hash.
        listing = session.execute(
            select(SourceListingRef).where(
                SourceListingRef.external_id == "lvr-2222"
            )
        ).scalar_one()
        new_snap = listing.latest_snapshot
        assert new_snap is not None
        # And the snapshot row matches the updated content_hash.
        assert listing.latest_content_hash == new_snap.content_hash


def test_rescrape_unchanged_returns_none(
    tmp_path: Path,
    engine_factory,
    portal,
    lever_board,
) -> None:
    session_factory = engine_factory()
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    http = _wire_http(lever_board)
    svc, _ = _build_service(session_factory, http, tmp_path, when)

    svc.run_full_for_portal(portal)
    with session_factory() as session:
        listing = session.execute(
            select(SourceListingRef).where(
                SourceListingRef.external_id == "lvr-1111"
            )
        ).scalar_one()
        listing_id = listing.id

    snap = svc.rescrape_listing(listing_id, portal)
    assert snap is None
    with session_factory() as session:
        listing = session.get(SourceListingRef, listing_id)
        assert listing is not None
        assert listing.last_checked_at is not None


def test_rescrape_changed_writes_snapshot(
    tmp_path: Path,
    engine_factory,
    portal,
    lever_board,
) -> None:
    session_factory = engine_factory()
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    http = _wire_http(lever_board)
    svc, _ = _build_service(session_factory, http, tmp_path, when)
    svc.run_full_for_portal(portal)

    with session_factory() as session:
        listing = session.execute(
            select(SourceListingRef).where(
                SourceListingRef.external_id == "lvr-1111"
            )
        ).scalar_one()
        listing_id = listing.id

    # Update the per-listing JSON response so the next scrape hashes
    # differently. The pipeline cache is scoped per-run, so a fresh
    # service instance with a fresh FakeHttpClient effectively flushes it.
    lever_board[0]["description"] = "<p>NEW description.</p>"
    http2 = _wire_http(lever_board)
    later = datetime(2026, 5, 15, 13, 0, tzinfo=timezone.utc)
    svc2, store2 = _build_service(
        session_factory,
        http2,
        tmp_path,
        later,
        raw_dir="raw2",
        snapshot_id="snap-2",
    )

    snap = svc2.rescrape_listing(listing_id, portal)
    assert snap is not None
    assert snap.storage_key.endswith("snap-2.json")
    # The artifact JSON contains the new description.
    body = json.loads(
        (store2.root / snap.storage_key).read_text(encoding="utf-8")
    )
    assert body["raw"]["description_html"] == "<p>NEW description.</p>"


def test_find_due_portals_schedules_full_then_incremental(
    tmp_path: Path,
    engine_factory,
    portal,
    lever_board,
) -> None:
    session_factory = engine_factory()
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    http = _wire_http(lever_board)
    svc, _ = _build_service(session_factory, http, tmp_path, when)

    # First tick: never run -> full.
    due = svc.find_due_portal_ids([portal])
    assert due == [("lever-test", "full")]

    svc.run_full_for_portal(portal)

    # Right after the full run -> not yet due (interval is 15 min).
    due = svc.find_due_portal_ids([portal], now=when)
    assert due == []

    # Past the interval -> incremental.
    later = when.replace(hour=12, minute=20)
    due = svc.find_due_portal_ids([portal], now=later)
    assert due == [("lever-test", "incremental")]


def _build_portal_config(tmp_path: Path, portal_id: str = "demo", icon: str | None = None) -> object:
    icon_line = f"\n    icon: {icon}" if icon else ""
    yaml_text = (
        f"version: 1\nportals:\n"
        f"  - id: {portal_id}\n"
        f"    name: Demo {portal_id}\n"
        f"    base_url: https://example.com\n"
        f"    default_driver: json_api{icon_line}\n"
        f"    discovery:\n"
        f"      full:\n"
        f"        start_urls: [\"/jobs\"]\n"
        f"        items_path: \"$\"\n"
        f"        external_id_path: \"id\"\n"
        f"        listing_url_path: \"url\"\n"
        f"    scraping:\n"
        f"      driver: json_api\n"
        f"      detail_url_template: \"/jobs/{{external_id}}\"\n"
        f"      fields:\n"
        f"        title: \"title\"\n"
    )
    cfg_path = tmp_path / f"p_{portal_id}.yml"
    cfg_path.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(cfg_path, env={}).portals[0]


def _build_minimal_service(engine_factory) -> "IngestionService":
    from unittest.mock import MagicMock
    from jobfitengine_ingestion import FakeHttpClient, FilesystemArtifactStore
    import tempfile

    session_factory = engine_factory()
    http = FakeHttpClient()
    tmp = tempfile.mkdtemp()
    store = FilesystemArtifactStore(Path(tmp))
    return IngestionService(
        session_factory=session_factory,
        http=http,
        store=store,
        clock=lambda: datetime(2026, 5, 28, 12, 0, tzinfo=timezone.utc),
        policy_factory=lambda portal, h: h,
    )


def test_upsert_portal_writes_icon_filename(engine_factory, tmp_path: Path) -> None:
    svc = _build_minimal_service(engine_factory)
    portal_cfg = _build_portal_config(tmp_path, icon="demo.svg")

    with svc._session_factory() as s:
        row = svc._upsert_portal(s, portal_cfg)
        s.commit()

    with svc._session_factory() as s:
        again = s.get(type(row), row.id)
        assert again.icon_filename == "demo.svg"


def test_upsert_portal_icon_filename_update(engine_factory, tmp_path: Path) -> None:
    svc = _build_minimal_service(engine_factory)
    cfg1 = _build_portal_config(tmp_path, portal_id="demo-upd", icon="old.svg")
    cfg2 = _build_portal_config(tmp_path, portal_id="demo-upd", icon="new.svg")

    with svc._session_factory() as s:
        svc._upsert_portal(s, cfg1)
        s.commit()
    with svc._session_factory() as s:
        svc._upsert_portal(s, cfg2)
        s.commit()
    with svc._session_factory() as s:
        from sqlalchemy import select as sa_select
        row = s.execute(
            sa_select(IngestionPortal).where(IngestionPortal.portal_id == "demo-upd")
        ).scalar_one()
        assert row.icon_filename == "new.svg"
