"""matching_maintenance: drift-triggered retrain + anti-hot-loop baseline (M30-T2).

Drives :class:`MatchMaintenanceService` and ``matching_maintenance_callable``
against an in-memory sqlite schema (no broker) with a lowered drift floor, so
the tests seed a handful of divergent labels rather than 25.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from _support import configure_sqlite_savepoints

from app.core.config import settings
from app.db.base import Base
from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, User, UserProfile
from app.models.matching import (
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
)
from app.services.matching import MatchMaintenanceService
from opencareerbazaar_deduplication import MatchReason

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)

_MIN_LABELS = 3
_BASE = datetime(2026, 7, 1, tzinfo=timezone.utc)


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    yield sessionmaker(eng)
    eng.dispose()


@pytest.fixture(autouse=True)
def _small_drift_floor(monkeypatch):
    """Lower the 25-label drift floor so a few divergent labels cross it."""
    monkeypatch.setattr(settings, "matching_drift_min_labels", _MIN_LABELS)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _add_cluster(s) -> JobCluster:
    cluster = JobCluster(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency-fill-v1",
        fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
        title="Backend Engineer",
        description_markdown="md",
        description_plain="Python and SQL role.",
        skills=["python", "sql"],
    )
    s.add(cluster)
    s.flush()
    return cluster


def _new_profile(s, *, status: ProfileStatus = ProfileStatus.FINALIZED) -> UserProfile:
    user = User(
        email=f"{uuid.uuid4().hex}@example.com", password_hash=TEST_PASSWORD_HASH
    )
    s.add(user)
    s.flush()
    profile = UserProfile(user_id=user.id, name="Main", status=status)
    s.add(profile)
    s.flush()
    return profile


def _add_model(
    s,
    profile_id: uuid.UUID,
    status: MatchModelStatus,
    *,
    trained_at: datetime | None = None,
    created_at: datetime | None = None,
) -> MatchModel:
    model = MatchModel(
        profile_id=profile_id,
        status=status,
        feature_extractor="tfidf_structured_v1",
        trained_at=trained_at,
    )
    if status == MatchModelStatus.ACTIVE:
        model.mlflow_run_id = "run"
        model.mlflow_model_uri = "runs:/run/model/pipeline.pkl"
        model.activated_at = trained_at or _utcnow()
    if created_at is not None:
        model.created_at = created_at
    s.add(model)
    s.flush()
    return model


def _add_score(
    s,
    profile_id: uuid.UUID,
    *,
    score: float,
    model_predicted: float | None,
    source: MatchScoreSource,
    label_updated_at: datetime | None,
) -> None:
    cluster = _add_cluster(s)
    s.add(
        MatchScore(
            profile_id=profile_id,
            cluster_id=cluster.id,
            score=Decimal(str(score)),
            model_predicted=(
                None if model_predicted is None else Decimal(str(model_predicted))
            ),
            source=source,
            label_updated_at=label_updated_at,
            scored_at=_utcnow(),
        )
    )


def _add_divergent_labels(
    s,
    profile_id: uuid.UUID,
    *,
    count: int,
    label_updated_at: datetime,
    source: MatchScoreSource = MatchScoreSource.LLM,
) -> None:
    """Labels whose value (1.0) disagrees with the model prediction (0.0) by > 0.15."""
    for _ in range(count):
        _add_score(
            s,
            profile_id,
            score=1.0,
            model_predicted=0.0,
            source=source,
            label_updated_at=label_updated_at,
        )


def test_divergent_batch_crosses_threshold(session):
    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=_BASE + timedelta(days=1)
        )
        s.commit()
        profile_id = profile.id

    with session() as s:
        assert MatchMaintenanceService(s).check_drift(profile_id) is True
        assert MatchMaintenanceService(s).drifted_profile_ids() == [profile_id]


def test_below_threshold_does_not_trigger(session):
    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS - 1, label_updated_at=_BASE + timedelta(days=1)
        )
        # Non-divergent labels (agree with the model) must not push it over.
        for _ in range(5):
            _add_score(
                s,
                profile.id,
                score=0.5,
                model_predicted=0.5,
                source=MatchScoreSource.LLM,
                label_updated_at=_BASE + timedelta(days=1),
            )
        s.commit()
        profile_id = profile.id

    with session() as s:
        assert MatchMaintenanceService(s).check_drift(profile_id) is False
        assert MatchMaintenanceService(s).drifted_profile_ids() == []


def test_rejected_retrain_labels_do_not_retrigger_but_fresh_batch_does(session):
    """Anti-hot-loop: a rejected retrain's trained_at raises the baseline."""
    reject_at = _BASE + timedelta(days=2)
    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        _add_model(s, profile.id, MatchModelStatus.REJECTED, trained_at=reject_at)
        # The batch the rejected retrain already consumed (before its trained_at).
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=_BASE + timedelta(days=1)
        )
        s.commit()
        profile_id = profile.id

    with session() as s:
        assert MatchMaintenanceService(s).check_drift(profile_id) is False

    with session() as s:
        _add_divergent_labels(
            s, profile_id, count=_MIN_LABELS, label_updated_at=reject_at + timedelta(days=1)
        )
        s.commit()

    with session() as s:
        assert MatchMaintenanceService(s).check_drift(profile_id) is True


def test_model_source_and_null_prediction_excluded(session):
    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        after = _BASE + timedelta(days=1)
        # source=model rows are the model's own predictions, not labels.
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=after,
            source=MatchScoreSource.MODEL,
        )
        # Labels with no recorded model prediction cannot be scored for drift.
        for _ in range(_MIN_LABELS):
            _add_score(
                s,
                profile.id,
                score=1.0,
                model_predicted=None,
                source=MatchScoreSource.LLM,
                label_updated_at=after,
            )
        s.commit()
        profile_id = profile.id

    with session() as s:
        assert MatchMaintenanceService(s).check_drift(profile_id) is False


def test_young_candidate_guard_skips_enqueue(session):
    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        _add_model(
            s, profile.id, MatchModelStatus.CANDIDATE, created_at=_utcnow()
        )
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=_BASE + timedelta(days=1)
        )
        s.commit()
        profile_id = profile.id

    with session() as s:
        # The profile has drifted, but a train is already in flight.
        assert MatchMaintenanceService(s).check_drift(profile_id) is True
        assert MatchMaintenanceService(s).drifted_profile_ids() == []


def test_profile_without_active_model_skipped(session):
    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.REJECTED, trained_at=_BASE)
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=_BASE + timedelta(days=1)
        )
        s.commit()
        profile_id = profile.id

    with session() as s:
        assert MatchMaintenanceService(s).check_drift(profile_id) is False
        assert MatchMaintenanceService(s).drifted_profile_ids() == []


def test_never_trained_rejected_does_not_break_baseline(session):
    """A rejected candidate with NULL trained_at must not poison the baseline."""
    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        # Label-floor rejection: never trained, so trained_at is NULL.
        _add_model(s, profile.id, MatchModelStatus.REJECTED, trained_at=None)
        # A label before the baseline (active.trained_at) must stay excluded.
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=_BASE - timedelta(days=1)
        )
        # And a fresh divergent batch after it must count.
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=_BASE + timedelta(days=1)
        )
        s.commit()
        profile_id = profile.id

    with session() as s:
        assert MatchMaintenanceService(s).check_drift(profile_id) is True


def test_maintenance_callable_enqueues_drifted_profiles(session):
    import app.workers.matching_tasks as mt

    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS, label_updated_at=_BASE + timedelta(days=1)
        )
        s.commit()
        profile_id = profile.id

    enqueued: list[uuid.UUID] = []
    result = mt.matching_maintenance_callable(
        session_factory=session, enqueue_train=enqueued.append
    )

    assert enqueued == [profile_id]
    assert result == [profile_id]


def test_maintenance_callable_enqueues_nothing_below_threshold(session):
    import app.workers.matching_tasks as mt

    with session() as s:
        profile = _new_profile(s)
        _add_model(s, profile.id, MatchModelStatus.ACTIVE, trained_at=_BASE)
        _add_divergent_labels(
            s, profile.id, count=_MIN_LABELS - 1, label_updated_at=_BASE + timedelta(days=1)
        )
        s.commit()

    enqueued: list[uuid.UUID] = []
    result = mt.matching_maintenance_callable(
        session_factory=session, enqueue_train=enqueued.append
    )

    assert enqueued == []
    assert result == []
