from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from _support import configure_sqlite_savepoints
from app.db.base import Base
from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, User, UserProfile
from app.models.matching import (
    MatchDispatchState,
    MatchFeedback,
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    MatchTrickleState,
)
from opencareerbazaar_deduplication import MatchReason

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)


def _profile(db: Session) -> UserProfile:
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash=TEST_PASSWORD_HASH)
    db.add(user)
    db.flush()
    profile = UserProfile(user_id=user.id, name="Main", status=ProfileStatus.FINALIZED)
    db.add(profile)
    db.commit()
    return profile


def _cluster(db: Session) -> JobCluster:
    cluster = JobCluster(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency-fill-v1",
        fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
        title="Senior Engineer",
        description_markdown="A job.",
    )
    db.add(cluster)
    db.commit()
    return cluster


def test_match_score_round_trip(db: Session) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    scored_at = datetime(2026, 7, 12, 10, 30, tzinfo=timezone.utc)
    score = MatchScore(
        profile_id=profile.id,
        cluster_id=cluster.id,
        score=Decimal("0.875"),
        subscores={"skills": 0.9, "experience": 0.8},
        rationale="Strong overlap.",
        source=MatchScoreSource.LLM,
        prompt_key="matching/score_fit",
        prompt_version=1,
        scored_at=scored_at,
    )
    db.add(score)
    db.commit()
    db.expire_all()

    loaded = db.get(MatchScore, score.id)
    assert loaded is not None
    assert loaded.score == Decimal("0.875")
    assert loaded.subscores == {"skills": 0.9, "experience": 0.8}
    assert loaded.source == MatchScoreSource.LLM
    assert loaded.prompt_key == "matching/score_fit"
    assert loaded.prompt_version == 1
    assert loaded.feedback is None
    assert loaded.feedback_at is None
    assert loaded.created_at is not None
    assert loaded.updated_at is not None


def test_match_score_feedback_round_trips(db: Session) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    score = MatchScore(
        profile_id=profile.id,
        cluster_id=cluster.id,
        score=Decimal("0.500"),
        source=MatchScoreSource.LLM,
        scored_at=datetime.now(tz=timezone.utc),
        feedback=MatchFeedback.UP,
        feedback_at=datetime.now(tz=timezone.utc),
    )
    db.add(score)
    db.commit()
    db.expire_all()

    loaded = db.get(MatchScore, score.id)
    assert loaded is not None
    assert loaded.feedback == MatchFeedback.UP
    assert loaded.feedback_at is not None


def test_match_score_drift_fields_round_trip(db: Session) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    stamped = datetime(2026, 7, 14, 9, 0, tzinfo=timezone.utc)
    score = MatchScore(
        profile_id=profile.id,
        cluster_id=cluster.id,
        score=Decimal("1.000"),
        source=MatchScoreSource.FEEDBACK,
        feedback=MatchFeedback.UP,
        model_predicted=Decimal("0.640"),
        label_updated_at=stamped,
        scored_at=datetime.now(tz=timezone.utc),
    )
    db.add(score)
    db.commit()
    db.expire_all()

    loaded = db.get(MatchScore, score.id)
    assert loaded is not None
    assert loaded.model_predicted == Decimal("0.640")
    assert loaded.label_updated_at.replace(tzinfo=timezone.utc) == stamped


def test_match_score_drift_fields_default_null(db: Session) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    score = MatchScore(
        profile_id=profile.id,
        cluster_id=cluster.id,
        score=Decimal("0.500"),
        source=MatchScoreSource.LLM,
        scored_at=datetime.now(tz=timezone.utc),
    )
    db.add(score)
    db.commit()
    db.expire_all()

    loaded = db.get(MatchScore, score.id)
    assert loaded is not None
    assert loaded.model_predicted is None
    assert loaded.label_updated_at is None


def test_match_trickle_state_round_trip(db: Session) -> None:
    profile = _profile(db)
    last_run = datetime(2026, 7, 14, 6, 0, tzinfo=timezone.utc)
    db.add(MatchTrickleState(profile_id=profile.id, last_run_at=last_run))
    db.commit()
    db.expire_all()

    loaded = db.get(MatchTrickleState, profile.id)
    assert loaded is not None
    assert loaded.last_run_at.replace(tzinfo=timezone.utc) == last_run


def test_match_trickle_state_last_run_nullable(db: Session) -> None:
    profile = _profile(db)
    db.add(MatchTrickleState(profile_id=profile.id))
    db.commit()
    db.expire_all()

    loaded = db.get(MatchTrickleState, profile.id)
    assert loaded is not None
    assert loaded.last_run_at is None


def test_match_score_pair_unique(db: Session) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    common = dict(
        profile_id=profile.id,
        cluster_id=cluster.id,
        source=MatchScoreSource.LLM,
        scored_at=datetime.now(tz=timezone.utc),
    )
    db.add(MatchScore(score=Decimal("0.100"), **common))
    db.commit()
    db.add(MatchScore(score=Decimal("0.200"), **common))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


@pytest.mark.parametrize("bad_score", [Decimal("1.001"), Decimal("-0.001")])
def test_match_score_check_rejects_out_of_range(db: Session, bad_score: Decimal) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    db.add(
        MatchScore(
            profile_id=profile.id,
            cluster_id=cluster.id,
            score=bad_score,
            source=MatchScoreSource.LLM,
            scored_at=datetime.now(tz=timezone.utc),
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_match_scoring_job_defaults(db: Session) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    job = MatchScoringJob(profile_id=profile.id, cluster_id=cluster.id)
    db.add(job)
    db.commit()
    db.expire_all()

    loaded = db.get(MatchScoringJob, job.id)
    assert loaded is not None
    assert loaded.status == MatchScoringJobStatus.QUEUED
    assert loaded.attempts == 0
    assert loaded.last_error is None
    assert loaded.enqueued_at is not None
    assert loaded.started_at is None
    assert loaded.completed_at is None


def test_match_scoring_job_pair_unique(db: Session) -> None:
    profile = _profile(db)
    cluster = _cluster(db)
    db.add(MatchScoringJob(profile_id=profile.id, cluster_id=cluster.id))
    db.commit()
    db.add(MatchScoringJob(profile_id=profile.id, cluster_id=cluster.id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_match_dispatch_state_singleton_allows_id_one(db: Session) -> None:
    db.add(MatchDispatchState(id=1))
    db.commit()
    db.expire_all()

    loaded = db.get(MatchDispatchState, 1)
    assert loaded is not None
    assert loaded.enhancer_watermark is None
    assert loaded.updated_at is not None


def test_match_dispatch_state_singleton_check_rejects_other_id(db: Session) -> None:
    db.add(MatchDispatchState(id=2))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def _model(
    profile: UserProfile,
    status: MatchModelStatus,
    *,
    extractor: str = "tfidf_structured_v1",
) -> MatchModel:
    return MatchModel(
        profile_id=profile.id,
        status=status,
        feature_extractor=extractor,
    )


def test_match_model_round_trip(db: Session) -> None:
    profile = _profile(db)
    model = MatchModel(
        profile_id=profile.id,
        status=MatchModelStatus.CANDIDATE,
        feature_extractor="tfidf_structured_v1",
    )
    db.add(model)
    db.commit()
    db.expire_all()

    loaded = db.get(MatchModel, model.id)
    assert loaded is not None
    assert loaded.status == MatchModelStatus.CANDIDATE
    assert loaded.feature_extractor == "tfidf_structured_v1"
    assert loaded.mlflow_run_id is None
    assert loaded.mlflow_model_uri is None
    assert loaded.label_count == 0
    assert loaded.feedback_label_count == 0
    assert loaded.holdout_mae is None
    assert loaded.holdout_r2 is None
    assert loaded.trained_at is None
    assert loaded.activated_at is None
    assert loaded.created_at is not None
    assert loaded.updated_at is not None


def test_match_model_second_active_per_profile_rejected(db: Session) -> None:
    profile = _profile(db)
    db.add(_model(profile, MatchModelStatus.ACTIVE))
    db.commit()

    db.add(_model(profile, MatchModelStatus.ACTIVE))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_match_model_partial_index_allows_non_active_duplicates(db: Session) -> None:
    profile = _profile(db)
    db.add(_model(profile, MatchModelStatus.ACTIVE))
    db.add(_model(profile, MatchModelStatus.CANDIDATE))
    db.add(_model(profile, MatchModelStatus.CANDIDATE))
    db.add(_model(profile, MatchModelStatus.REJECTED))
    db.add(_model(profile, MatchModelStatus.REJECTED))
    db.add(_model(profile, MatchModelStatus.RETIRED))
    db.add(_model(profile, MatchModelStatus.RETIRED))
    db.commit()

    active_count = (
        db.query(MatchModel)
        .filter(
            MatchModel.profile_id == profile.id,
            MatchModel.status == MatchModelStatus.ACTIVE,
        )
        .count()
    )
    total = db.query(MatchModel).filter(MatchModel.profile_id == profile.id).count()
    assert active_count == 1
    assert total == 7


def test_match_model_active_allowed_for_different_profiles(db: Session) -> None:
    profile_a = _profile(db)
    profile_b = _profile(db)
    db.add(_model(profile_a, MatchModelStatus.ACTIVE))
    db.add(_model(profile_b, MatchModelStatus.ACTIVE))
    db.commit()

    active_total = (
        db.query(MatchModel).filter(MatchModel.status == MatchModelStatus.ACTIVE).count()
    )
    assert active_total == 2


def test_match_score_model_version_fk_sets_null_on_model_delete() -> None:
    """Deleting a model row nulls the referencing ``match_scores`` rows.

    Verified on an FK-enabled sqlite engine; the default test engine does not
    enforce foreign keys, so ``ON DELETE SET NULL`` cannot be observed there.
    """
    engine = configure_sqlite_savepoints(
        create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        ),
        enable_foreign_keys=True,
    )
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            profile = _profile(session)
            cluster = _cluster(session)
            model = _model(profile, MatchModelStatus.ACTIVE)
            session.add(model)
            session.commit()

            score = MatchScore(
                profile_id=profile.id,
                cluster_id=cluster.id,
                score=Decimal("0.750"),
                source=MatchScoreSource.MODEL,
                model_version_id=model.id,
                scored_at=datetime.now(tz=timezone.utc),
            )
            session.add(score)
            session.commit()

            session.delete(model)
            session.commit()
            session.expire_all()

            loaded = session.get(MatchScore, score.id)
            assert loaded is not None
            assert loaded.model_version_id is None
    finally:
        Base.metadata.drop_all(engine)
