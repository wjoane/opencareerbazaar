"""MatchFeedbackService set/clear/idempotency/ownership (M28-T2)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, User, UserProfile
from app.models.matching import MatchFeedback, MatchScore, MatchScoreSource
from app.services.matching import (
    MatchFeedbackService,
    MatchScoreNotFoundError,
    ProfileNotFoundError,
    SubscoresUnavailableError,
)
from opencareerbazaar_deduplication import MatchReason
from opencareerbazaar_matching import NoScorableDimensionsError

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


def _cluster(db: Session, title: str = "Software Engineer") -> JobCluster:
    cluster = JobCluster(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency_fill",
        fingerprint_loose="fp_" + uuid.uuid4().hex[:8],
        title=title,
        description_markdown="# Job",
        member_count=1,
    )
    db.add(cluster)
    db.commit()
    return cluster


_UNSET = object()


def _score(
    db: Session,
    profile: UserProfile,
    cluster: JobCluster,
    *,
    score: str = "0.900",
    source: MatchScoreSource = MatchScoreSource.LLM,
    feedback: MatchFeedback | None = None,
    subscores: object = _UNSET,
    rationale: str | None = "Strong fit",
) -> MatchScore:
    row = MatchScore(
        profile_id=profile.id,
        cluster_id=cluster.id,
        score=Decimal(score),
        source=source,
        feedback=feedback,
        subscores={"skills": 0.9} if subscores is _UNSET else subscores,
        rationale=rationale,
        scored_at=_utcnow(),
    )
    db.add(row)
    db.commit()
    return row


def _service(db: Session, user: User) -> MatchFeedbackService:
    return MatchFeedbackService(db, user_id=user.id)


@pytest.mark.parametrize(
    ("feedback", "expected"),
    [
        (MatchFeedback.UP, Decimal("1.000")),
        (MatchFeedback.DOWN, Decimal("0.000")),
        (MatchFeedback.DISMISSED, Decimal("0.000")),
    ],
)
def test_set_feedback_overrides_score_and_source(
    db: Session, user: User, feedback: MatchFeedback, expected: Decimal
) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster, subscores={"skills": 0.5}, rationale="original")

    result = _service(db, user).set_feedback(profile.id, cluster.id, feedback)

    assert result.score == expected
    assert result.source == MatchScoreSource.FEEDBACK
    assert result.feedback == feedback
    assert result.feedback_at is not None
    assert result.subscores == {"skills": 0.5}
    assert result.rationale == "original"


def test_clear_recomputes_from_preserved_subscores(db: Session, user: User) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster, subscores={"skills": 0.9}, rationale="original")

    svc = _service(db, user)
    svc.set_feedback(profile.id, cluster.id, MatchFeedback.DOWN)
    cleared = svc.set_feedback(profile.id, cluster.id, None)

    assert cleared.feedback is None
    assert cleared.feedback_at is None
    assert cleared.source == MatchScoreSource.LLM
    assert cleared.score == Decimal("0.900")
    assert cleared.subscores == {"skills": 0.9}
    assert cleared.rationale == "original"


def test_set_then_clear_round_trip_restores_score(db: Session, user: User) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster, score="0.900", subscores={"skills": 0.9})
    svc = _service(db, user)

    svc.set_feedback(profile.id, cluster.id, MatchFeedback.UP)
    restored = svc.set_feedback(profile.id, cluster.id, None)

    assert restored.score == Decimal("0.900")
    assert restored.source == MatchScoreSource.LLM


def test_clear_without_subscores_raises(db: Session, user: User) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster, feedback=MatchFeedback.DOWN, subscores=None)

    with pytest.raises(SubscoresUnavailableError):
        _service(db, user).set_feedback(profile.id, cluster.id, None)


def test_clear_with_all_null_subscores_raises_no_scorable(
    db: Session, user: User
) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster, feedback=MatchFeedback.DOWN, subscores={})

    with pytest.raises(NoScorableDimensionsError):
        _service(db, user).set_feedback(profile.id, cluster.id, None)


def test_set_same_feedback_is_idempotent(db: Session, user: User) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster)
    svc = _service(db, user)

    first = svc.set_feedback(profile.id, cluster.id, MatchFeedback.UP)
    stamp = first.feedback_at
    second = svc.set_feedback(profile.id, cluster.id, MatchFeedback.UP)

    assert second.feedback == MatchFeedback.UP
    assert second.feedback_at == stamp
    assert second.score == Decimal("1.000")


def test_clear_when_already_cleared_is_noop(db: Session, user: User) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster, subscores=None, feedback=None)

    result = _service(db, user).set_feedback(profile.id, cluster.id, None)

    assert result.feedback is None
    assert result.source == MatchScoreSource.LLM


def test_feedback_on_model_row_captures_model_predicted(
    db: Session, user: User
) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(
        db, profile, cluster, score="0.640", source=MatchScoreSource.MODEL
    )

    result = _service(db, user).set_feedback(profile.id, cluster.id, MatchFeedback.UP)

    assert result.model_predicted == Decimal("0.640")
    assert result.score == Decimal("1.000")
    assert result.source == MatchScoreSource.FEEDBACK
    assert result.label_updated_at is not None


def test_feedback_on_llm_row_leaves_model_predicted_null(
    db: Session, user: User
) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster, source=MatchScoreSource.LLM)

    result = _service(db, user).set_feedback(profile.id, cluster.id, MatchFeedback.DOWN)

    assert result.model_predicted is None
    assert result.label_updated_at is not None


def test_clear_feedback_leaves_drift_fields_untouched(
    db: Session, user: User
) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(
        db, profile, cluster, score="0.640", source=MatchScoreSource.MODEL,
        subscores={"skills": 0.9},
    )
    svc = _service(db, user)

    svc.set_feedback(profile.id, cluster.id, MatchFeedback.UP)
    stamp = svc.set_feedback(profile.id, cluster.id, MatchFeedback.UP).label_updated_at
    cleared = svc.set_feedback(profile.id, cluster.id, None)

    assert cleared.feedback is None
    assert cleared.model_predicted == Decimal("0.640")
    assert cleared.label_updated_at == stamp


def test_missing_score_raises_not_found(db: Session, user: User) -> None:
    profile = _profile(db, user)
    with pytest.raises(MatchScoreNotFoundError):
        _service(db, user).set_feedback(profile.id, uuid.uuid4(), MatchFeedback.UP)


def test_foreign_profile_raises_not_found(db: Session, user: User) -> None:
    profile = _profile(db, user)
    cluster = _cluster(db)
    _score(db, profile, cluster)

    other = User(email="intruder@example.com", password_hash=TEST_PASSWORD_HASH)
    db.add(other)
    db.commit()

    with pytest.raises(ProfileNotFoundError):
        _service(db, other).set_feedback(profile.id, cluster.id, MatchFeedback.UP)
