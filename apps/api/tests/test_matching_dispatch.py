"""MatchScoringDispatchService.backfill_profile + backfill task (M27-T5)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from _support import configure_sqlite_savepoints

from app.core.config import settings
from app.db.base import Base
from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, User, UserProfile
from app.models.enhancement import EnhancerJob, EnhancerJobStatus
from app.models.matching import (
    MatchDispatchState,
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
)
from app.schemas.clusters import ClusterFilters
from app.services.matching import MatchScoringDispatchService
from jobfitengine_deduplication import MatchReason
from jobfitengine_shared.logging import LogLevel

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


@pytest.fixture()
def user(db: Session) -> User:
    row = User(email=f"{uuid.uuid4().hex}@example.com", password_hash=TEST_PASSWORD_HASH)
    db.add(row)
    db.commit()
    return row


def _profile(db: Session, user: User) -> UserProfile:
    profile = UserProfile(
        user_id=user.id, name="Main", status=ProfileStatus.FINALIZED
    )
    db.add(profile)
    db.commit()
    return profile


def _filter(db: Session, profile: UserProfile, filters: ClusterFilters) -> None:
    db.add(
        ProfileMatchFilter(
            profile_id=profile.id,
            filters=filters.model_dump(mode="json", exclude_none=True),
        )
    )
    db.commit()


def _cluster(db: Session, *, created_at: datetime | None = None, **kwargs) -> JobCluster:
    defaults = dict(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency_fill",
        fingerprint_loose="fp_" + uuid.uuid4().hex[:8],
        title="Software Engineer",
        description_markdown="# Job",
        member_count=1,
    )
    defaults.update(kwargs)
    if created_at is not None:
        defaults["created_at"] = created_at
    cluster = JobCluster(**defaults)
    db.add(cluster)
    db.flush()
    return cluster


def _score(db: Session, profile: UserProfile, cluster: JobCluster) -> None:
    db.add(
        MatchScore(
            profile_id=profile.id,
            cluster_id=cluster.id,
            score=Decimal("0.500"),
            source=MatchScoreSource.LLM,
            scored_at=_utcnow(),
        )
    )
    db.commit()


def _recording_service(
    db: Session, enqueued: list[uuid.UUID]
) -> MatchScoringDispatchService:
    return MatchScoringDispatchService(db, enqueue_score=enqueued.append)


def test_widening_enqueues_only_unscored_delta(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())  # empty filter matches everything
    scored = _cluster(db, title="Already scored")
    unscored_a = _cluster(db, title="New A")
    unscored_b = _cluster(db, title="New B")
    db.commit()
    _score(db, profile, scored)

    enqueued: list[uuid.UUID] = []
    job_ids = _recording_service(db, enqueued).backfill_profile(profile.id)

    outbox = db.scalars(select(MatchScoringJob)).all()
    scored_clusters = {row.cluster_id for row in outbox}
    assert scored_clusters == {unscored_a.id, unscored_b.id}
    assert set(enqueued) == {row.id for row in outbox}
    assert set(job_ids) == set(enqueued)
    assert scored.id not in scored_clusters


def test_narrowing_enqueues_nothing_and_deletes_nothing(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    already = _cluster(db, title="Already scored")
    db.commit()
    _score(db, profile, already)
    # Pre-existing outbox row for an unrelated already-scored cluster.
    existing_job = MatchScoringJob(profile_id=profile.id, cluster_id=already.id)
    db.add(existing_job)
    db.commit()

    scores_before = db.scalars(select(MatchScore)).all()
    outbox_before = {row.id for row in db.scalars(select(MatchScoringJob)).all()}

    enqueued: list[uuid.UUID] = []
    job_ids = _recording_service(db, enqueued).backfill_profile(profile.id)

    assert job_ids == []
    assert enqueued == []
    assert {s.id for s in db.scalars(select(MatchScore)).all()} == {
        s.id for s in scores_before
    }
    assert {r.id for r in db.scalars(select(MatchScoringJob)).all()} == outbox_before


def test_cap_honored_newest_first(db: Session, user: User, monkeypatch) -> None:
    monkeypatch.setattr(settings, "matching_profile_scoring_cap", 500)
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())

    base = _utcnow()
    oldest = _cluster(db, title="oldest", created_at=base)
    for i in range(1, 501):
        _cluster(db, title=f"c{i}", created_at=base + timedelta(seconds=i))
    db.commit()

    enqueued: list[uuid.UUID] = []
    job_ids = _recording_service(db, enqueued).backfill_profile(profile.id)

    outbox = db.scalars(select(MatchScoringJob)).all()
    assert len(outbox) == 500
    assert len(job_ids) == 500
    scored_clusters = {row.cluster_id for row in outbox}
    assert oldest.id not in scored_clusters


def test_existing_queued_pair_not_reenqueued(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    cluster = _cluster(db, title="Queued")
    db.commit()
    db.add(MatchScoringJob(profile_id=profile.id, cluster_id=cluster.id))
    db.commit()

    enqueued: list[uuid.UUID] = []
    job_ids = _recording_service(db, enqueued).backfill_profile(profile.id)

    assert job_ids == []
    assert enqueued == []
    assert len(db.scalars(select(MatchScoringJob)).all()) == 1


def test_no_filter_is_noop(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _cluster(db, title="Unmatched")
    db.commit()

    enqueued: list[uuid.UUID] = []
    job_ids = _recording_service(db, enqueued).backfill_profile(profile.id)

    assert job_ids == []
    assert enqueued == []
    assert db.scalars(select(MatchScoringJob)).first() is None


def _naive(dt: datetime) -> datetime:
    """Drop tzinfo (converting to UTC first) so sqlite round-trips compare cleanly."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.replace(tzinfo=None)


def _dispatch_state(db: Session, watermark: datetime | None = None) -> MatchDispatchState:
    state = MatchDispatchState(id=1, enhancer_watermark=watermark)
    db.add(state)
    db.commit()
    return state


def _enhance(
    db: Session,
    cluster: JobCluster,
    *,
    completed_at: datetime,
    status: EnhancerJobStatus = EnhancerJobStatus.COMPLETED,
) -> None:
    db.add(
        EnhancerJob(
            cluster_id=cluster.id,
            status=status.value,
            completed_at=completed_at,
        )
    )
    db.commit()


def test_tick_null_watermark_processes_all(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    _dispatch_state(db, watermark=None)
    base = _utcnow()
    a = _cluster(db, title="A")
    b = _cluster(db, title="B")
    db.commit()
    _enhance(db, a, completed_at=base)
    _enhance(db, b, completed_at=base + timedelta(seconds=5))

    enqueued: list[uuid.UUID] = []
    job_ids = _recording_service(db, enqueued).dispatch_new_clusters()

    outbox = db.scalars(select(MatchScoringJob)).all()
    assert {row.cluster_id for row in outbox} == {a.id, b.id}
    assert set(enqueued) == {row.id for row in outbox}
    assert set(job_ids) == set(enqueued)


def test_tick_advances_watermark_to_max_completed(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    _dispatch_state(db, watermark=None)
    base = _utcnow()
    older = _cluster(db, title="older")
    newer = _cluster(db, title="newer")
    db.commit()
    latest = base + timedelta(seconds=30)
    _enhance(db, older, completed_at=base)
    _enhance(db, newer, completed_at=latest)

    _recording_service(db, []).dispatch_new_clusters()

    state = db.get(MatchDispatchState, 1)
    assert _naive(state.enhancer_watermark) == _naive(latest)


def test_tick_only_considers_clusters_past_watermark(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    base = _utcnow()
    _dispatch_state(db, watermark=base)
    stale = _cluster(db, title="already dispatched")
    fresh = _cluster(db, title="new since watermark")
    db.commit()
    _enhance(db, stale, completed_at=base - timedelta(seconds=10))
    _enhance(db, fresh, completed_at=base + timedelta(seconds=10))

    enqueued: list[uuid.UUID] = []
    _recording_service(db, enqueued).dispatch_new_clusters()

    outbox = db.scalars(select(MatchScoringJob)).all()
    assert {row.cluster_id for row in outbox} == {fresh.id}


def test_tick_is_idempotent(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    _dispatch_state(db, watermark=None)
    cluster = _cluster(db, title="Enhanced")
    db.commit()
    _enhance(db, cluster, completed_at=_utcnow())

    first = _recording_service(db, []).dispatch_new_clusters()
    assert len(first) == 1

    second_enqueued: list[uuid.UUID] = []
    second = _recording_service(db, second_enqueued).dispatch_new_clusters()

    assert second == []
    assert second_enqueued == []
    assert len(db.scalars(select(MatchScoringJob)).all()) == 1


def test_tick_no_duplicate_when_watermark_reset(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    state = _dispatch_state(db, watermark=None)
    cluster = _cluster(db, title="Enhanced")
    db.commit()
    _enhance(db, cluster, completed_at=_utcnow())

    _recording_service(db, []).dispatch_new_clusters()

    # A re-enhanced / re-merged cluster re-enters as a candidate: reset the
    # watermark and re-run; ON CONFLICT keeps the outbox free of duplicates.
    state.enhancer_watermark = None
    db.commit()
    enqueued: list[uuid.UUID] = []
    job_ids = _recording_service(db, enqueued).dispatch_new_clusters()

    assert job_ids == []
    assert enqueued == []
    assert len(db.scalars(select(MatchScoringJob)).all()) == 1


def test_tick_skipped_enhancement_clusters_included(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    _dispatch_state(db, watermark=None)
    cluster = _cluster(db, title="Skipped enhancement")
    db.commit()
    _enhance(db, cluster, completed_at=_utcnow(), status=EnhancerJobStatus.SKIPPED)

    job_ids = _recording_service(db, []).dispatch_new_clusters()

    outbox = db.scalars(select(MatchScoringJob)).all()
    assert len(job_ids) == 1
    assert {row.cluster_id for row in outbox} == {cluster.id}


def test_tick_ignores_unfinished_enhancement(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    _dispatch_state(db, watermark=None)
    cluster = _cluster(db, title="Still enhancing")
    db.commit()
    db.add(
        EnhancerJob(
            cluster_id=cluster.id,
            status=EnhancerJobStatus.IN_PROGRESS.value,
            completed_at=None,
        )
    )
    db.commit()

    job_ids = _recording_service(db, []).dispatch_new_clusters()

    assert job_ids == []
    assert db.scalars(select(MatchScoringJob)).first() is None
    assert db.get(MatchDispatchState, 1).enhancer_watermark is None


def test_tick_non_finalized_profile_excluded(db: Session, user: User) -> None:
    profile = UserProfile(user_id=user.id, name="Draft", status=ProfileStatus.READY)
    db.add(profile)
    db.commit()
    _filter(db, profile, ClusterFilters())
    _dispatch_state(db, watermark=None)
    cluster = _cluster(db, title="Enhanced")
    db.commit()
    _enhance(db, cluster, completed_at=_utcnow())

    job_ids = _recording_service(db, []).dispatch_new_clusters()

    assert job_ids == []
    assert db.scalars(select(MatchScoringJob)).first() is None


def test_tick_already_scored_cluster_not_reenqueued(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    _dispatch_state(db, watermark=None)
    cluster = _cluster(db, title="Scored")
    db.commit()
    _score(db, profile, cluster)
    _enhance(db, cluster, completed_at=_utcnow())

    job_ids = _recording_service(db, []).dispatch_new_clusters()

    assert job_ids == []
    assert db.scalars(select(MatchScoringJob)).first() is None


def test_tick_candidates_outside_filter_not_enqueued(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters(skills=["python"]))
    _dispatch_state(db, watermark=None)
    matching = _cluster(db, title="Python role", skills=["python"])
    other = _cluster(db, title="Java role", skills=["java"])
    db.commit()
    now = _utcnow()
    _enhance(db, matching, completed_at=now)
    _enhance(db, other, completed_at=now + timedelta(seconds=1))

    _recording_service(db, []).dispatch_new_clusters()

    outbox = db.scalars(select(MatchScoringJob)).all()
    assert {row.cluster_id for row in outbox} == {matching.id}


def test_tick_invalid_stored_filter_skips_profile_without_crashing(
    db: Session, user: User, log_records
) -> None:
    good = _profile(db, user)
    _filter(db, good, ClusterFilters())
    bad = UserProfile(user_id=user.id, name="Broken", status=ProfileStatus.FINALIZED)
    db.add(bad)
    db.commit()
    # Persist a filter that no longer validates (enum drift): bypass the schema.
    db.add(
        ProfileMatchFilter(
            profile_id=bad.id, filters={"employment_type": ["not_a_real_type"]}
        )
    )
    db.commit()
    _dispatch_state(db, watermark=None)
    cluster = _cluster(db, title="Enhanced")
    db.commit()
    _enhance(db, cluster, completed_at=_utcnow())

    job_ids = _recording_service(db, []).dispatch_new_clusters()

    outbox = db.scalars(select(MatchScoringJob)).all()
    assert {row.profile_id for row in outbox} == {good.id}
    assert {row.cluster_id for row in outbox} == {cluster.id}
    assert len(job_ids) == 1
    warns = [
        r
        for r in log_records
        if r.level == LogLevel.WARN
        and r.message == "match dispatch: stored filter no longer valid, skipping profile"
    ]
    assert warns, "expected a warn log for the invalid stored filter"
    assert warns[0].context["profile_id"] == str(bad.id)


def test_tick_no_candidates_leaves_watermark(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    base = _utcnow()
    _dispatch_state(db, watermark=base)

    job_ids = _recording_service(db, []).dispatch_new_clusters()

    assert job_ids == []
    assert _naive(db.get(MatchDispatchState, 1).enhancer_watermark) == _naive(base)


@pytest.fixture()
def session_factory(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    local = sessionmaker(eng)
    yield local
    eng.dispose()


def test_backfill_task_inserts_and_enqueues(session_factory) -> None:
    import app.workers.matching_tasks as mt

    with session_factory() as s:
        user = User(
            email=f"{uuid.uuid4().hex}@example.com", password_hash=TEST_PASSWORD_HASH
        )
        s.add(user)
        s.flush()
        profile = UserProfile(
            user_id=user.id, name="Main", status=ProfileStatus.FINALIZED
        )
        s.add(profile)
        s.flush()
        s.add(ProfileMatchFilter(profile_id=profile.id, filters={}))
        cluster = JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="recency_fill",
            fingerprint_loose="fp_" + uuid.uuid4().hex[:8],
            title="Backend Engineer",
            description_markdown="# Job",
        )
        s.add(cluster)
        s.commit()
        profile_id = profile.id

    enqueued: list[uuid.UUID] = []
    job_ids = mt.backfill_profile_matches_callable(
        str(profile_id),
        session_factory=session_factory,
        enqueue_score=enqueued.append,
    )

    assert len(job_ids) == 1
    assert enqueued == job_ids
    with session_factory() as s:
        row = s.scalars(select(MatchScoringJob)).one()
        assert row.id == job_ids[0]
        assert row.status == MatchScoringJobStatus.QUEUED
