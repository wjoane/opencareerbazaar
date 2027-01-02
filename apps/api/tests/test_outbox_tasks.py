"""drain_stalled_outboxes: redrive stalled normalizer/dedup/enhancer rows."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from _support import configure_sqlite_savepoints

import app.workers.outbox_tasks as ot
from app.db.base import Base
from app.models import (
    cluster as cluster_models,
    enhancement as enh_models,
    ingestion as ing,
    matching as matching_models,
)
from opencareerbazaar_deduplication import DedupJobStatus

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
STALE_AFTER = 300.0
OLD = NOW - timedelta(seconds=600)  # past the staleness cutoff
RECENT = NOW - timedelta(seconds=10)  # well inside the cutoff


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    yield Local
    eng.dispose()


class _Recorder:
    def __init__(self) -> None:
        self.ids: list[str] = []

    def delay(self, task_id: str) -> None:
        self.ids.append(task_id)


@pytest.fixture()
def recorders(monkeypatch):
    rec = {
        "normalizer": _Recorder(),
        "enhancer": _Recorder(),
        "dedup": _Recorder(),
        "match": _Recorder(),
    }
    monkeypatch.setattr(ot, "normalize_listing", rec["normalizer"])
    monkeypatch.setattr(ot, "enhance_cluster", rec["enhancer"])
    monkeypatch.setattr(ot, "deduplicate_version", rec["dedup"])
    monkeypatch.setattr(ot, "score_match", rec["match"])
    return rec


def _normalizer(s, *, status="queued", marker=OLD, attempts=0) -> uuid.UUID:
    row = ing.NormalizerJob(
        portal_uid=uuid.uuid4(),
        source_listing_ref_uid=uuid.uuid4(),
        raw_snapshot_uid=uuid.uuid4(),
        status=status,
        attempts=attempts,
        created_at=marker,
        started_at=None,
        completed_at=marker if status in ("completed", "skipped", "failed") else None,
    )
    s.add(row)
    s.flush()
    return row.id


def _enhancer(
    s, *, status=enh_models.EnhancerJobStatus.QUEUED, marker=OLD, attempts=0
) -> uuid.UUID:
    cluster_id = uuid.uuid4()
    terminal = status in (
        enh_models.EnhancerJobStatus.COMPLETED,
        enh_models.EnhancerJobStatus.SKIPPED,
        enh_models.EnhancerJobStatus.FAILED,
    )
    s.add(
        enh_models.EnhancerJob(
            cluster_id=cluster_id,
            status=status,
            attempts=attempts,
            enqueued_at=marker,
            started_at=None,
            completed_at=marker if terminal else None,
        )
    )
    s.flush()
    return cluster_id


def _dedup(s, *, status=DedupJobStatus.PENDING, marker=OLD, attempts=0) -> uuid.UUID:
    version_id = uuid.uuid4()
    s.add(
        cluster_models.DedupJob(
            job_version_id=version_id,
            status=status,
            attempt_count=attempts,
            enqueued_at=marker,
            processed_at=marker if status == DedupJobStatus.DONE else None,
        )
    )
    s.flush()
    return version_id


def _match_scoring(
    s, *, status=matching_models.MatchScoringJobStatus.QUEUED, marker=OLD, attempts=0
) -> uuid.UUID:
    profile_id, cluster_id = uuid.uuid4(), uuid.uuid4()
    terminal = status in (
        matching_models.MatchScoringJobStatus.COMPLETED,
        matching_models.MatchScoringJobStatus.SKIPPED,
        matching_models.MatchScoringJobStatus.FAILED,
    )
    row = matching_models.MatchScoringJob(
        profile_id=profile_id,
        cluster_id=cluster_id,
        status=status,
        attempts=attempts,
        enqueued_at=marker,
        started_at=None,
        completed_at=marker if terminal else None,
    )
    s.add(row)
    s.flush()
    return row.id


def _is_now(ts: datetime) -> bool:
    """SQLite hands datetimes back tz-naive; compare wall-clock instants only."""
    return ts is not None and ts.replace(tzinfo=None) == NOW.replace(tzinfo=None)


def _drain(session_factory, **kw):
    return ot.drain_stalled_outboxes_callable(
        session_factory=session_factory,
        now=NOW,
        stale_after_seconds=STALE_AFTER,
        max_attempts=5,
        batch_size=100,
        **kw,
    )


def test_redrives_one_stalled_row_per_outbox(session, recorders):
    with session() as s:
        norm_id = _normalizer(s)
        enh_cid = _enhancer(s)
        ded_vid = _dedup(s)
        match_id = _match_scoring(s)
        s.commit()

    counts = _drain(session)

    assert counts == {
        "normalizer_jobs": 1,
        "enhancer_jobs": 1,
        "dedup_jobs": 1,
        "match_scoring_jobs": 1,
    }
    assert recorders["normalizer"].ids == [str(norm_id)]
    assert recorders["enhancer"].ids == [str(enh_cid)]
    assert recorders["dedup"].ids == [str(ded_vid)]
    assert recorders["match"].ids == [str(match_id)]

    with session() as s:
        norm = s.scalars(select(ing.NormalizerJob)).one()
        assert norm.status == "in_progress" and _is_now(norm.started_at)
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "in_progress" and _is_now(enh.started_at)
        ded = s.scalars(select(cluster_models.DedupJob)).one()
        assert ded.status == DedupJobStatus.IN_PROGRESS and _is_now(ded.enqueued_at)
        match = s.scalars(select(matching_models.MatchScoringJob)).one()
        assert match.status == "in_progress" and _is_now(match.started_at)


def test_fresh_rows_are_not_redriven(session, recorders):
    with session() as s:
        _normalizer(s, marker=RECENT)
        _enhancer(s, marker=RECENT)
        _dedup(s, marker=RECENT)
        _match_scoring(s, marker=RECENT)
        s.commit()

    counts = _drain(session)

    assert counts == {
        "normalizer_jobs": 0,
        "enhancer_jobs": 0,
        "dedup_jobs": 0,
        "match_scoring_jobs": 0,
    }
    assert recorders["enhancer"].ids == []
    assert recorders["match"].ids == []


def test_terminal_rows_are_not_redriven(session, recorders):
    with session() as s:
        _normalizer(s, status="completed")
        _normalizer(s, status="skipped")
        _enhancer(s, status=enh_models.EnhancerJobStatus.COMPLETED)
        _enhancer(s, status=enh_models.EnhancerJobStatus.SKIPPED)
        _dedup(s, status=DedupJobStatus.DONE)
        s.commit()

    counts = _drain(session)

    assert sum(counts.values()) == 0


def test_failed_row_redriven_only_under_attempt_cap(session, recorders):
    with session() as s:
        under_cap = _enhancer(s, status=enh_models.EnhancerJobStatus.FAILED, attempts=4)
        _enhancer(s, status=enh_models.EnhancerJobStatus.FAILED, attempts=5)  # at cap
        s.commit()

    counts = _drain(session)

    assert counts["enhancer_jobs"] == 1
    assert recorders["enhancer"].ids == [str(under_cap)]


def test_enqueue_false_requeues_row_without_dispatching(session, recorders):
    with session() as s:
        _enhancer(s)
        s.commit()

    counts = ot.drain_stalled_outboxes_callable(
        session_factory=session,
        now=NOW,
        enqueue=False,
        stale_after_seconds=STALE_AFTER,
        max_attempts=5,
        batch_size=100,
    )

    assert counts["enhancer_jobs"] == 1
    assert recorders["enhancer"].ids == []  # no dispatch
    with session() as s:
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "in_progress"  # row was still requeued in place


def test_batch_size_caps_redrives_per_tick(session, recorders):
    with session() as s:
        for _ in range(5):
            _enhancer(s)
        s.commit()

    counts = ot.drain_stalled_outboxes_callable(
        session_factory=session,
        now=NOW,
        stale_after_seconds=STALE_AFTER,
        max_attempts=5,
        batch_size=2,
    )

    assert counts["enhancer_jobs"] == 2
    assert len(recorders["enhancer"].ids) == 2


def test_redrives_stalled_match_scoring_row(session, recorders):
    """The fourth outbox spec redrives a stalled match_scoring_jobs row."""
    with session() as s:
        stalled = _match_scoring(s)  # queued + OLD marker => stalled
        _match_scoring(s, marker=RECENT)  # fresh => untouched
        _match_scoring(
            s, status=matching_models.MatchScoringJobStatus.COMPLETED
        )  # terminal => untouched
        s.commit()

    counts = _drain(session)

    assert counts["match_scoring_jobs"] == 1
    assert recorders["match"].ids == [str(stalled)]
    with session() as s:
        row = s.get(matching_models.MatchScoringJob, stalled)
        assert row.status == "in_progress" and _is_now(row.started_at)


def test_failed_match_scoring_row_redriven_only_under_attempt_cap(session, recorders):
    with session() as s:
        under_cap = _match_scoring(
            s, status=matching_models.MatchScoringJobStatus.FAILED, attempts=4
        )
        _match_scoring(
            s, status=matching_models.MatchScoringJobStatus.FAILED, attempts=5
        )  # at cap => not redriven
        s.commit()

    counts = _drain(session)

    assert counts["match_scoring_jobs"] == 1
    assert recorders["match"].ids == [str(under_cap)]


def test_poison_match_scoring_row_stops_redriving_at_max_attempts(session, recorders, monkeypatch):
    """A match_scoring_jobs row that fails every attempt is redriven exactly
    ``settings.outbox_drain_max_attempts`` times, then abandoned (M30-T5).

    Locks in the poison-message contract end-to-end against the drain's own
    ``settings.outbox_drain_max_attempts`` (not a hard-coded cap): each drain
    tick redrives the FAILED row while the worker keeps failing it; once the
    attempt count reaches the cap the row leaves the redrive set for good.
    """
    monkeypatch.setattr(ot.settings, "outbox_drain_max_attempts", 3)

    with session() as s:
        job_id = _match_scoring(s, status=matching_models.MatchScoringJobStatus.FAILED, attempts=0)
        s.commit()

    redrives = 0
    for _ in range(ot.settings.outbox_drain_max_attempts + 3):
        counts = ot.drain_stalled_outboxes_callable(
            session_factory=session,
            now=NOW,
            stale_after_seconds=STALE_AFTER,
            batch_size=100,
        )
        if counts["match_scoring_jobs"] == 0:
            break
        redrives += 1
        # Simulate the worker consuming the redriven row and failing it again:
        # bump the attempt count and age it back past the staleness cutoff so the
        # next tick reconsiders it (the real worker's ``_begin_attempt`` /
        # ``_mark_failed`` do exactly this).
        with session() as s:
            row = s.get(matching_models.MatchScoringJob, job_id)
            row.status = matching_models.MatchScoringJobStatus.FAILED
            row.attempts += 1
            row.started_at = OLD
            row.completed_at = OLD
            s.commit()

    assert redrives == ot.settings.outbox_drain_max_attempts
    assert recorders["match"].ids == [str(job_id)] * redrives
    with session() as s:
        row = s.get(matching_models.MatchScoringJob, job_id)
        assert row.attempts == ot.settings.outbox_drain_max_attempts
        assert row.status == matching_models.MatchScoringJobStatus.FAILED
