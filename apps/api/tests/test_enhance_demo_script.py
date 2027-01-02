"""Unit tests for ``app.scripts.enhance_demo`` (M21 cluster drain).

The script drains cluster-keyed ``enhancer_jobs`` rows. These tests run
against an in-memory SQLite database and stub
:func:`enhance_cluster_callable` so the wrapper-layer behavior — queue
selection, ``--retry-failed`` semantics, ``--limit``, and exit codes — can
be exercised without the LLM gateway or a real broker.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models import cluster as cluster_models, enhancement as enh_models
from app.models.enhancement import EnhancerJobStatus
from app.scripts import enhance_demo
from opencareerbazaar_deduplication import MatchReason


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
    status: EnhancerJobStatus = EnhancerJobStatus.QUEUED,
) -> uuid.UUID:
    """Seed one cluster + ``enhancer_jobs`` row and return the cluster id."""

    with factory() as s:
        cluster = cluster_models.JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="recency-fill-v1",
            fingerprint_loose=f"sha256:{uuid.uuid4()}",
            member_count=1,
            merged_at=datetime.now(tz=timezone.utc),
            title="t",
            description_markdown="d",
        )
        s.add(cluster)
        s.flush()
        s.add(
            enh_models.EnhancerJob(
                cluster_id=cluster.id,
                status=status,
                enqueued_at=datetime.now(tz=timezone.utc),
            )
        )
        s.commit()
        return cluster.id


def _stub_callable_setting(factory, status: EnhancerJobStatus, *, record=None):
    """Return a fake ``enhance_cluster_callable`` that flips the row status."""

    def _fake(*, cluster_id, **kwargs):
        if record is not None:
            record.append(cluster_id)
        with factory() as s:
            row = s.scalars(
                select(enh_models.EnhancerJob).where(
                    enh_models.EnhancerJob.cluster_id == uuid.UUID(cluster_id)
                )
            ).one()
            row.status = status
            s.commit()

    return _fake


@pytest.fixture()
def _patched_factory(session_factory, monkeypatch):
    monkeypatch.setattr(enhance_demo, "get_session_factory", lambda: session_factory)
    return session_factory


def test_empty_queue_returns_2(_patched_factory, tmp_path):
    rc = enhance_demo.main(["--out", str(tmp_path)])
    assert rc == 2


def test_happy_path_marks_completed_and_returns_0(_patched_factory, monkeypatch, tmp_path):
    factory = _patched_factory
    _seed_enhancer_job(factory)
    _seed_enhancer_job(factory)
    monkeypatch.setattr(
        enhance_demo,
        "enhance_cluster_callable",
        _stub_callable_setting(factory, EnhancerJobStatus.COMPLETED),
    )

    rc = enhance_demo.main(["--out", str(tmp_path)])

    assert rc == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_jobs"] == 2
    assert summary["completed"] == 2
    assert summary["failed"] == 0


def test_skipped_counts_as_success(_patched_factory, monkeypatch, tmp_path):
    factory = _patched_factory
    _seed_enhancer_job(factory)
    monkeypatch.setattr(
        enhance_demo,
        "enhance_cluster_callable",
        _stub_callable_setting(factory, EnhancerJobStatus.SKIPPED),
    )

    rc = enhance_demo.main(["--out", str(tmp_path)])

    assert rc == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["skipped"] == 1


def test_any_failed_job_returns_1(_patched_factory, monkeypatch, tmp_path):
    factory = _patched_factory
    _seed_enhancer_job(factory)
    monkeypatch.setattr(
        enhance_demo,
        "enhance_cluster_callable",
        _stub_callable_setting(factory, EnhancerJobStatus.FAILED),
    )

    rc = enhance_demo.main(["--out", str(tmp_path)])

    assert rc == 1
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["failed"] == 1


def test_callable_exception_is_swallowed_and_counted(_patched_factory, monkeypatch, tmp_path):
    factory = _patched_factory
    _seed_enhancer_job(factory, status=EnhancerJobStatus.QUEUED)

    def _boom(*, cluster_id, **kwargs):
        with factory() as s:
            row = s.scalars(select(enh_models.EnhancerJob)).one()
            row.status = EnhancerJobStatus.FAILED
            s.commit()
        raise RuntimeError("transient")

    monkeypatch.setattr(enhance_demo, "enhance_cluster_callable", _boom)

    rc = enhance_demo.main(["--out", str(tmp_path)])

    assert rc == 1  # failure counted, demo not aborted


def test_limit_caps_processed_count(_patched_factory, monkeypatch, tmp_path):
    factory = _patched_factory
    for _ in range(3):
        _seed_enhancer_job(factory)
    seen: list[str] = []
    monkeypatch.setattr(
        enhance_demo,
        "enhance_cluster_callable",
        _stub_callable_setting(factory, EnhancerJobStatus.COMPLETED, record=seen),
    )

    rc = enhance_demo.main(["--limit", "2", "--out", str(tmp_path)])

    assert rc == 0
    assert len(seen) == 2
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["selected_jobs"] == 2


def test_retry_failed_includes_failed_rows(_patched_factory, monkeypatch, tmp_path):
    factory = _patched_factory
    _seed_enhancer_job(factory, status=EnhancerJobStatus.FAILED)
    seen: list[str] = []
    monkeypatch.setattr(
        enhance_demo,
        "enhance_cluster_callable",
        _stub_callable_setting(factory, EnhancerJobStatus.COMPLETED, record=seen),
    )

    # Without the flag the failed row is invisible.
    assert enhance_demo.main(["--out", str(tmp_path)]) == 2
    assert seen == []

    rc = enhance_demo.main(["--retry-failed", "--out", str(tmp_path)])

    assert rc == 0
    assert len(seen) == 1


def test_failed_job_is_retried_once_before_it_counts_as_failed(
    _patched_factory, monkeypatch, tmp_path
):
    factory = _patched_factory
    _seed_enhancer_job(factory)
    outcomes = iter([EnhancerJobStatus.FAILED, EnhancerJobStatus.COMPLETED])
    monkeypatch.setattr(
        enhance_demo,
        "enhance_cluster_callable",
        lambda **kwargs: _stub_callable_setting(factory, next(outcomes))(**kwargs),
    )

    rc = enhance_demo.main(["--out", str(tmp_path)])

    assert rc == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert (summary["processed"], summary["completed"], summary["failed"]) == (1, 1, 0)
