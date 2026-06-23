"""Unit tests for ``app.scripts.normalize_demo``.

The script drains ``normalizer_jobs`` rows out of Postgres. These tests
run against an in-memory SQLite database and stub
:func:`normalize_listing_callable` so the wrapper-layer behavior — queue
selection, portal filter, exit semantics — can be exercised without
the worker pipeline or a real broker.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models import ingestion as ing
from app.scripts import normalize_demo


@pytest.fixture()
def session_factory():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Local = sessionmaker(bind=eng, expire_on_commit=False)
    yield Local
    eng.dispose()


def _seed_norm_job(
    factory,
    *,
    portal_slug: str,
    external_id: str = "ext",
    status: str = "queued",
) -> uuid.UUID:
    with factory() as s:
        portal = s.execute(
            select(ing.IngestionPortal).where(
                ing.IngestionPortal.portal_id == portal_slug
            )
        ).scalar_one_or_none()
        if portal is None:
            portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
            s.add(portal)
            s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id=external_id,
            canonical_url=f"https://x/{external_id}",
            listing_url=f"https://x/{external_id}",
        )
        s.add(listing)
        s.flush()
        snap = ing.RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            driver="json_api",
            storage_key=f"{portal_slug}/{external_id}/s.json",
            content_hash=f"sha256:{external_id}",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snap)
        s.flush()
        nj = ing.NormalizerJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snap.id,
            status=status,
        )
        s.add(nj)
        s.commit()
        return nj.id


def test_empty_queue_returns_2(session_factory, monkeypatch, tmp_path):
    monkeypatch.setattr(normalize_demo, "get_session_factory", lambda: session_factory)
    code = normalize_demo.main(["--out", str(tmp_path)])
    assert code == 2


def test_empty_queue_for_scope_returns_2(session_factory, monkeypatch, tmp_path):
    """A queued job exists, but no row matches the requested portal filter."""

    _seed_norm_job(session_factory, portal_slug="real-portal")
    monkeypatch.setattr(normalize_demo, "get_session_factory", lambda: session_factory)

    code = normalize_demo.main(
        ["--portal", "missing-portal", "--out", str(tmp_path)]
    )
    assert code == 2


def test_happy_path_marks_completed_and_returns_0(
    session_factory, monkeypatch, tmp_path
):
    job_id = _seed_norm_job(session_factory, portal_slug="portal-a")
    monkeypatch.setattr(normalize_demo, "get_session_factory", lambda: session_factory)
    seen_enqueue_flags: list[bool | None] = []

    def _fake_normalize(*, normalizer_job_id, **_kwargs):
        seen_enqueue_flags.append(_kwargs.get("enqueue_enhance_task"))
        with session_factory() as s:
            row = s.scalars(
                select(ing.NormalizerJob).where(
                    ing.NormalizerJob.id == uuid.UUID(normalizer_job_id)
                )
            ).one()
            row.status = "completed"
            s.commit()

    monkeypatch.setattr(normalize_demo, "normalize_listing_callable", _fake_normalize)

    code = normalize_demo.main(["--out", str(tmp_path)])

    assert code == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_jobs"] == 1
    assert summary["completed"] == 1
    assert summary["failed"] == 0
    assert summary["portal_histogram"] == {"portal-a": 1}
    assert seen_enqueue_flags == [False]

    with session_factory() as s:
        assert s.get(ing.NormalizerJob, job_id).status == "completed"


def test_any_failed_job_returns_1(session_factory, monkeypatch, tmp_path):
    _seed_norm_job(session_factory, portal_slug="a", external_id="ok")
    _seed_norm_job(session_factory, portal_slug="a", external_id="bad")
    monkeypatch.setattr(normalize_demo, "get_session_factory", lambda: session_factory)

    def _fake_normalize(*, normalizer_job_id, **_kwargs):
        with session_factory() as s:
            row = s.scalars(
                select(ing.NormalizerJob).where(
                    ing.NormalizerJob.id == uuid.UUID(normalizer_job_id)
                )
            ).one()
            listing = s.get(ing.SourceListingRef, row.source_listing_ref_uid)
            row.status = "failed" if listing.external_id == "bad" else "completed"
            s.commit()

    monkeypatch.setattr(normalize_demo, "normalize_listing_callable", _fake_normalize)

    code = normalize_demo.main(["--out", str(tmp_path)])

    assert code == 1
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["completed"] == 1
    assert summary["failed"] == 1


def test_portal_filter_restricts_queue(session_factory, monkeypatch, tmp_path):
    target = _seed_norm_job(session_factory, portal_slug="wanted", external_id="w1")
    other = _seed_norm_job(session_factory, portal_slug="other", external_id="o1")
    monkeypatch.setattr(normalize_demo, "get_session_factory", lambda: session_factory)

    seen: list[uuid.UUID] = []

    def _fake_normalize(*, normalizer_job_id, **_kwargs):
        seen.append(uuid.UUID(normalizer_job_id))
        with session_factory() as s:
            row = s.scalars(
                select(ing.NormalizerJob).where(
                    ing.NormalizerJob.id == uuid.UUID(normalizer_job_id)
                )
            ).one()
            row.status = "completed"
            s.commit()

    monkeypatch.setattr(normalize_demo, "normalize_listing_callable", _fake_normalize)

    code = normalize_demo.main(["--portal", "wanted", "--out", str(tmp_path)])

    assert code == 0
    assert seen == [target]
    with session_factory() as s:
        assert s.get(ing.NormalizerJob, other).status == "queued"


def test_limit_caps_processed_count(session_factory, monkeypatch, tmp_path):
    _seed_norm_job(session_factory, portal_slug="a", external_id="x1")
    _seed_norm_job(session_factory, portal_slug="a", external_id="x2")
    _seed_norm_job(session_factory, portal_slug="a", external_id="x3")
    monkeypatch.setattr(normalize_demo, "get_session_factory", lambda: session_factory)

    def _fake_normalize(*, normalizer_job_id, **_kwargs):
        with session_factory() as s:
            row = s.scalars(
                select(ing.NormalizerJob).where(
                    ing.NormalizerJob.id == uuid.UUID(normalizer_job_id)
                )
            ).one()
            row.status = "completed"
            s.commit()

    monkeypatch.setattr(normalize_demo, "normalize_listing_callable", _fake_normalize)

    code = normalize_demo.main(["--limit", "2", "--out", str(tmp_path)])
    assert code == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_jobs"] == 2
    assert summary["processed"] == 2
