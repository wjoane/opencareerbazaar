"""MatchQueryService list + stats endpoints (M28-T1)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, User, UserProfile
from app.models.matching import (
    MatchFeedback,
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
)
from app.schemas.clusters import ClusterFilters, ClusterPage
from app.services.matching import (
    InvalidStoredFilterError,
    MatchQueryService,
    ProfileNotFoundError,
)
from opencareerbazaar_deduplication import MatchReason
from opencareerbazaar_shared.enums import Seniority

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
    profile = UserProfile(user_id=user.id, name="Main", status=ProfileStatus.FINALIZED)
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


def _cluster(db: Session, **kwargs) -> JobCluster:
    defaults = dict(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency_fill",
        fingerprint_loose="fp_" + uuid.uuid4().hex[:8],
        title="Software Engineer",
        description_markdown="# Job",
        member_count=1,
    )
    defaults.update(kwargs)
    cluster = JobCluster(**defaults)
    db.add(cluster)
    db.commit()
    return cluster


def _score(
    db: Session,
    profile: UserProfile,
    cluster: JobCluster,
    *,
    score: str = "0.500",
    source: MatchScoreSource = MatchScoreSource.LLM,
    feedback: MatchFeedback | None = None,
    scored_at: datetime | None = None,
    subscores: dict | None = None,
    rationale: str | None = None,
) -> MatchScore:
    row = MatchScore(
        profile_id=profile.id,
        cluster_id=cluster.id,
        score=Decimal(score),
        source=source,
        feedback=feedback,
        subscores=subscores,
        rationale=rationale,
        scored_at=scored_at or _utcnow(),
    )
    db.add(row)
    db.commit()
    return row


def _job(
    db: Session,
    profile: UserProfile,
    cluster: JobCluster,
    status: MatchScoringJobStatus,
) -> None:
    db.add(
        MatchScoringJob(
            profile_id=profile.id,
            cluster_id=cluster.id,
            status=status.value,
        )
    )
    db.commit()


def _service(db: Session, user: User) -> MatchQueryService:
    return MatchQueryService(db, user_id=user.id)


def _page() -> ClusterPage:
    return ClusterPage(limit=20, offset=0)


def test_list_returns_scored_clusters_with_threshold(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    cluster = _cluster(db)
    _score(
        db,
        profile,
        cluster,
        score="0.800",
        subscores={"skills": 0.9},
        rationale="Strong fit",
    )

    result = _service(db, user).list_matches(profile.id, page=_page())

    assert result.total == 1
    assert result.threshold == pytest.approx(0.60)
    assert result.limit == 20
    assert result.offset == 0
    item = result.items[0]
    assert item.id == cluster.id
    assert item.score == Decimal("0.800")
    assert item.subscores == {"skills": 0.9}
    assert item.rationale == "Strong fit"
    assert item.source == MatchScoreSource.LLM
    assert item.feedback is None


def test_narrowing_filter_hides_rows_but_scores_persist(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    senior = _cluster(db, title="Senior", seniority=Seniority.SENIOR)
    junior = _cluster(db, title="Junior", seniority=Seniority.JUNIOR)
    _score(db, profile, senior)
    _score(db, profile, junior)

    wide = _service(db, user).list_matches(profile.id, page=_page())
    assert wide.total == 2

    db.query(ProfileMatchFilter).filter_by(profile_id=profile.id).delete()
    _filter(db, profile, ClusterFilters(seniority=[Seniority.SENIOR]))

    narrowed = _service(db, user).list_matches(profile.id, page=_page())
    assert narrowed.total == 1
    assert narrowed.items[0].id == senior.id
    assert db.scalars(select(MatchScore.id)).all().__len__() == 2


def test_dismissed_excluded_by_default_included_on_flag(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    kept = _cluster(db, title="Kept")
    dismissed = _cluster(db, title="Dismissed")
    _score(db, profile, kept)
    _score(db, profile, dismissed, feedback=MatchFeedback.DISMISSED)

    default = _service(db, user).list_matches(profile.id, page=_page())
    assert {i.id for i in default.items} == {kept.id}

    with_dismissed = _service(db, user).list_matches(
        profile.id, page=_page(), include_dismissed=True
    )
    assert {i.id for i in with_dismissed.items} == {kept.id, dismissed.id}


def test_ordering_score_desc_then_scored_at_desc(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    base = _utcnow()
    low = _cluster(db, title="Low")
    high_old = _cluster(db, title="High old")
    high_new = _cluster(db, title="High new")
    _score(db, profile, low, score="0.400", scored_at=base)
    _score(db, profile, high_old, score="0.900", scored_at=base - timedelta(hours=1))
    _score(db, profile, high_new, score="0.900", scored_at=base)

    result = _service(db, user).list_matches(profile.id, page=_page())
    assert [i.id for i in result.items] == [high_new.id, high_old.id, low.id]


def test_pagination_limits_and_offsets(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())
    for idx in range(3):
        cluster = _cluster(db, title=f"C{idx}")
        _score(db, profile, cluster, score=f"0.{900 - idx * 100:03d}")

    page = _service(db, user).list_matches(
        profile.id, page=ClusterPage(limit=1, offset=1)
    )
    assert page.total == 3
    assert page.limit == 1
    assert page.offset == 1
    assert len(page.items) == 1


def test_no_stored_filter_shows_all_scored(db: Session, user: User) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster)

    result = _service(db, user).list_matches(profile.id, page=_page())
    assert result.total == 1
    assert result.items[0].id == cluster.id


def test_invalid_stored_filter_raises(db: Session, user: User) -> None:
    profile = _profile(db, user)
    db.add(
        ProfileMatchFilter(
            profile_id=profile.id, filters={"seniority": ["no_such_level"]}
        )
    )
    db.commit()
    with pytest.raises(InvalidStoredFilterError):
        _service(db, user).list_matches(profile.id, page=_page())


def test_foreign_profile_raises_not_found(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _filter(db, profile, ClusterFilters())

    other = User(email="intruder@example.com", password_hash=TEST_PASSWORD_HASH)
    db.add(other)
    db.commit()

    with pytest.raises(ProfileNotFoundError):
        _service(db, other).list_matches(profile.id, page=_page())
    with pytest.raises(ProfileNotFoundError):
        _service(db, other).stats(profile.id)


def test_missing_profile_raises_not_found(db: Session, user: User) -> None:
    with pytest.raises(ProfileNotFoundError):
        _service(db, user).list_matches(uuid.uuid4(), page=_page())


def test_stats_counts_and_source_breakdown(db: Session, user: User) -> None:
    profile = _profile(db, user)
    llm_a = _cluster(db, title="A")
    llm_b = _cluster(db, title="B")
    model_c = _cluster(db, title="C")
    _score(db, profile, llm_a, source=MatchScoreSource.LLM)
    _score(db, profile, llm_b, source=MatchScoreSource.LLM)
    _score(db, profile, model_c, source=MatchScoreSource.MODEL)

    _job(db, profile, _cluster(db, title="Q"), MatchScoringJobStatus.QUEUED)
    _job(db, profile, _cluster(db, title="IP"), MatchScoringJobStatus.IN_PROGRESS)
    _job(db, profile, _cluster(db, title="F"), MatchScoringJobStatus.FAILED)

    stats = _service(db, user).stats(profile.id)
    assert stats.scored == 3
    assert stats.pending == 2
    assert stats.failed == 1
    assert stats.by_source == {"llm": 2, "model": 1}
