"""Unit tests for ``app.scripts.enhance_demo``.

The script drains ``enhancer_jobs`` rows out of Postgres. These tests run
against an in-memory SQLite database and stub
:func:`enhance_version_callable` so the wrapper-layer behavior — queue
selection, portal filter, ``--retry-failed`` semantics, and exit codes —
can be exercised without the LLM gateway or a real broker.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models import canonical, ingestion as ing
from app.models.ingestion import EnhancerJobStatus
from app.scripts import enhance_demo
from jobfitengine_normalization.enums import NormalizationStatus


@pytest.fixture()
def session_factory():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Local = sessionmaker(bind=eng, expire_on_commit=False)
    yield Local
    eng.dispose()


def _seed_enhancer_job(
    factory,
    *,
    portal_slug: str,
    external_id: str = "x",
    status: EnhancerJobStatus = EnhancerJobStatus.QUEUED,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Seed one ``enhancer_jobs`` row and return (enhancer_job_id, version_id)."""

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
        co = canonical.Company(
            name_canonical=f"co-{external_id}",
            display_name=f"Co {external_id}",
        )
        s.add(co)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id=external_id,
            canonical_url=f"https://x/{external_id}",
            listing_url=f"https://x/{external_id}",
        )
        s.add(listing)
        s.flush()
        job = canonical.Job(
            company_id=co.id,
            portal_uid=portal.id,
            external_id=external_id,
            canonical_url=f"https://x/{external_id}",
            source_listing_ref_uid=listing.id,
        )
        s.add(job)
        s.flush()
        v = canonical.JobVersion(
            job_id=job.id,
            content_hash=f"h-{external_id}",
            is_current=True,
            normalization_status=NormalizationStatus.COMPLETED,
            normalizer_version="0",
            title="t",
            description_markdown="d",
            source_url=f"https://x/{external_id}",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash=f"sha256:s-{external_id}",
            fingerprint_loose=f"sha256:l-{external_id}",
        )
        s.add(v)
        s.flush()
        enh = ing.EnhancerJob(
            job_version_id=v.id,
            status=status,
            enqueued_at=datetime.now(tz=timezone.utc),
        )
        s.add(enh)
        s.commit()
        return enh.id, v.id


def _stub_callable_setting(factory, status: EnhancerJobStatus, *, record=None):
    """Return a fake ``enhance_version_callable`` that flips the row status."""

    def _fake(*, job_version_id, **kwargs):
        if record is not None:
            record.append(kwargs.get("enqueue_dedup_task"))
        with factory() as s:
            row = s.scalars(
                select(ing.EnhancerJob).where(
                    ing.EnhancerJob.job_version_id == uuid.UUID(job_version_id)
                )
            ).one()
            row.status = status
            s.commit()

    return _fake


def test_empty_queue_returns_2(session_factory, monkeypatch, tmp_path):
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)
    code = enhance_demo.main(["--out", str(tmp_path)])
    assert code == 2


def test_empty_queue_for_scope_returns_2(session_factory, monkeypatch, tmp_path):
    """A queued job exists, but no row matches the requested portal filter."""

    _seed_enhancer_job(session_factory, portal_slug="real-portal")
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)

    code = enhance_demo.main(["--portal", "missing-portal", "--out", str(tmp_path)])
    assert code == 2


def test_happy_path_marks_completed_and_returns_0(
    session_factory, monkeypatch, tmp_path
):
    job_id, _ = _seed_enhancer_job(session_factory, portal_slug="portal-a")
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)
    seen_dedup_flags: list[bool | None] = []
    monkeypatch.setattr(
        enhance_demo,
        "enhance_version_callable",
        _stub_callable_setting(
            session_factory, EnhancerJobStatus.COMPLETED, record=seen_dedup_flags
        ),
    )

    code = enhance_demo.main(["--out", str(tmp_path)])

    assert code == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_jobs"] == 1
    assert summary["completed"] == 1
    assert summary["skipped"] == 0
    assert summary["failed"] == 0
    assert summary["portal_histogram"] == {"portal-a": 1}
    # The synchronous demo must NOT fan out to Celery; it leaves the
    # DedupJob(PENDING) for `make dedup-demo` to drain.
    assert seen_dedup_flags == [False]

    with session_factory() as s:
        assert s.get(ing.EnhancerJob, job_id).status == EnhancerJobStatus.COMPLETED


def test_skipped_counts_as_success(session_factory, monkeypatch, tmp_path):
    """A portal with no enhancement config skips, still proceeds to dedup."""

    _seed_enhancer_job(session_factory, portal_slug="no-config")
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(
        enhance_demo,
        "enhance_version_callable",
        _stub_callable_setting(session_factory, EnhancerJobStatus.SKIPPED),
    )

    code = enhance_demo.main(["--out", str(tmp_path)])

    assert code == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["skipped"] == 1
    assert summary["completed"] == 0
    assert summary["failed"] == 0


def test_any_failed_job_returns_1(session_factory, monkeypatch, tmp_path):
    _seed_enhancer_job(session_factory, portal_slug="a", external_id="ok")
    _seed_enhancer_job(session_factory, portal_slug="a", external_id="bad")
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)

    def _fake(*, job_version_id, **_kwargs):
        with session_factory() as s:
            row = s.scalars(
                select(ing.EnhancerJob).where(
                    ing.EnhancerJob.job_version_id == uuid.UUID(job_version_id)
                )
            ).one()
            version = s.get(canonical.JobVersion, row.job_version_id)
            row.status = (
                EnhancerJobStatus.FAILED
                if version.content_hash == "h-bad"
                else EnhancerJobStatus.COMPLETED
            )
            s.commit()

    monkeypatch.setattr(enhance_demo, "enhance_version_callable", _fake)

    code = enhance_demo.main(["--out", str(tmp_path)])

    assert code == 1
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["completed"] == 1
    assert summary["failed"] == 1


def test_portal_filter_restricts_queue(session_factory, monkeypatch, tmp_path):
    _, wanted_v = _seed_enhancer_job(
        session_factory, portal_slug="wanted", external_id="w1"
    )
    _seed_enhancer_job(session_factory, portal_slug="other", external_id="o1")
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)

    seen: list[uuid.UUID] = []

    def _fake(*, job_version_id, **_kwargs):
        seen.append(uuid.UUID(job_version_id))
        with session_factory() as s:
            row = s.scalars(
                select(ing.EnhancerJob).where(
                    ing.EnhancerJob.job_version_id == uuid.UUID(job_version_id)
                )
            ).one()
            row.status = EnhancerJobStatus.COMPLETED
            s.commit()

    monkeypatch.setattr(enhance_demo, "enhance_version_callable", _fake)

    code = enhance_demo.main(["--portal", "wanted", "--out", str(tmp_path)])

    assert code == 0
    assert seen == [wanted_v]


def test_limit_caps_processed_count(session_factory, monkeypatch, tmp_path):
    _seed_enhancer_job(session_factory, portal_slug="a", external_id="x1")
    _seed_enhancer_job(session_factory, portal_slug="a", external_id="x2")
    _seed_enhancer_job(session_factory, portal_slug="a", external_id="x3")
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(
        enhance_demo,
        "enhance_version_callable",
        _stub_callable_setting(session_factory, EnhancerJobStatus.COMPLETED),
    )

    code = enhance_demo.main(["--limit", "2", "--out", str(tmp_path)])

    assert code == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_jobs"] == 2
    assert summary["processed"] == 2


def test_retry_failed_includes_failed_rows(session_factory, monkeypatch, tmp_path):
    """Without ``--retry-failed`` a FAILED row is invisible; with it, drained."""

    _seed_enhancer_job(
        session_factory,
        portal_slug="a",
        external_id="x",
        status=EnhancerJobStatus.FAILED,
    )
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(
        enhance_demo,
        "enhance_version_callable",
        _stub_callable_setting(session_factory, EnhancerJobStatus.COMPLETED),
    )

    assert enhance_demo.main(["--out", str(tmp_path)]) == 2
    assert enhance_demo.main(["--retry-failed", "--out", str(tmp_path)]) == 0
