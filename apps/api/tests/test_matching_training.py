"""train_match_model: label assembly, quality gate, activation, first-train (M29-T4).

The trainer and the MLflow log/load calls are injected fakes, so these tests
exercise the full lifecycle (guard, labels, gate, transactional activation,
first-train trigger) without scikit-learn fits or a tracking server.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from _support import configure_sqlite_savepoints

from app.core.config import settings
from app.db.base import Base
from app.models.cluster import JobCluster
from app.models.documents import (
    ProfileStatus,
    ProfileVersion,
    ProfileVersionSource,
    User,
    UserProfile,
)
from app.models.matching import (
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
    ProfileMatchFilter,
)
from app.services.matching import MatchTrainingService, training_service
from opencareerbazaar_deduplication import MatchReason
from opencareerbazaar_matching import LoggedModel, TrainingResult

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)

_PROFILE_DATA = {
    "contact": {"name": "Ada", "email": "ada@example.com", "location": "Berlin"},
    "skills": ["python", "sql"],
}
_LABEL = 0.5
_MIN_LABELS = 4


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    yield sessionmaker(eng)
    eng.dispose()


@pytest.fixture(autouse=True)
def _small_label_floor(monkeypatch):
    """Lower the 100-label floor so tests seed a handful of scores, not a hundred."""
    monkeypatch.setattr(settings, "matching_min_training_labels", _MIN_LABELS)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _seed_profile(
    session_factory,
    *,
    status: ProfileStatus = ProfileStatus.FINALIZED,
    with_filter: bool = True,
    with_version: bool = True,
    score_count: int = _MIN_LABELS,
    feedback_count: int = 0,
) -> uuid.UUID:
    """Create a profile with ``score_count`` LLM scores (``feedback_count`` fed back)."""
    with session_factory() as s:
        user = User(
            email=f"{uuid.uuid4().hex}@example.com", password_hash=TEST_PASSWORD_HASH
        )
        s.add(user)
        s.flush()
        profile = UserProfile(user_id=user.id, name="Main", status=status)
        s.add(profile)
        s.flush()
        if with_version:
            s.add(
                ProfileVersion(
                    profile_id=profile.id,
                    version=1,
                    data=_PROFILE_DATA,
                    source=ProfileVersionSource.MANUAL_EDIT,
                )
            )
        if with_filter:
            s.add(ProfileMatchFilter(profile_id=profile.id, filters={}))
        now = _utcnow()
        for index in range(score_count):
            cluster = JobCluster(
                match_reason=MatchReason.SINGLETON,
                merge_strategy="recency-fill-v1",
                fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
                title=f"Backend Engineer {index}",
                description_markdown="md",
                description_plain=f"Python and SQL role number {index}.",
                skills=["python", "sql"],
            )
            s.add(cluster)
            s.flush()
            is_feedback = index < feedback_count
            s.add(
                MatchScore(
                    profile_id=profile.id,
                    cluster_id=cluster.id,
                    score=Decimal(str(_LABEL)),
                    source=(
                        MatchScoreSource.FEEDBACK
                        if is_feedback
                        else MatchScoreSource.LLM
                    ),
                    scored_at=now,
                )
            )
        s.commit()
        return profile.id


def _add_active_model(session_factory, profile_id: uuid.UUID) -> uuid.UUID:
    with session_factory() as s:
        model = MatchModel(
            profile_id=profile_id,
            status=MatchModelStatus.ACTIVE,
            feature_extractor="tfidf_structured_v1",
            mlflow_run_id="incumbent-run",
            mlflow_model_uri="runs:/incumbent-run/model/pipeline.pkl",
            activated_at=_utcnow(),
        )
        s.add(model)
        s.commit()
        return model.id


class _ConstantPipeline:
    """A stand-in MatchPipeline whose raw prediction is a fixed value."""

    def __init__(self, value: float) -> None:
        self._value = value

    def predict_raw(self, jobs) -> np.ndarray:
        return np.full(len(jobs), self._value, dtype=float)


class _FakeTrainer:
    """Return a canned :class:`TrainingResult`; the first two examples are holdout."""

    def __init__(self, holdout_mae: float, holdout_r2: float = 0.5) -> None:
        self._mae = holdout_mae
        self._r2 = holdout_r2
        self.calls = 0

    def train(self, profile, examples) -> TrainingResult:
        self.calls += 1
        holdout = tuple(examples[:2])
        return TrainingResult(
            pipeline=_ConstantPipeline(_LABEL),
            holdout_mae=self._mae,
            holdout_r2=self._r2,
            n_train=len(examples) - len(holdout),
            n_holdout=len(holdout),
            holdout=holdout,
        )


def _fake_log_result(*_args, **_kwargs) -> LoggedModel:
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    return LoggedModel(run_id=run_id, model_uri=f"runs:/{run_id}/model/pipeline.pkl")


def _service(session, **overrides) -> MatchTrainingService:
    kwargs = dict(
        trainer=_FakeTrainer(holdout_mae=0.1),
        log_result=_fake_log_result,
        load_incumbent=lambda uri: _ConstantPipeline(_LABEL),
    )
    kwargs.update(overrides)
    return MatchTrainingService(session, **kwargs)


def test_first_train_activates(session):
    profile_id = _seed_profile(session)

    with session() as s:
        candidate = _service(s).train_profile(profile_id)
        assert candidate is not None

    with session() as s:
        model = s.scalars(select(MatchModel)).one()
        assert model.status == MatchModelStatus.ACTIVE
        assert model.activated_at is not None
        assert model.mlflow_run_id and model.mlflow_model_uri
        assert model.label_count == _MIN_LABELS
        assert model.holdout_mae == Decimal("0.1")


def test_models_bucket_is_created_before_the_run_is_logged(session, monkeypatch):
    profile_id = _seed_profile(session)
    calls: list[str] = []

    class _S3:
        def create_bucket(self, *, Bucket: str) -> None:
            calls.append(Bucket)

    def _log(*args, **kwargs) -> LoggedModel:
        calls.append("logged")
        return _fake_log_result(*args, **kwargs)

    monkeypatch.setattr(training_service, "build_s3_client", _S3)
    monkeypatch.setattr(training_service, "log_training_result", _log)

    with session() as s:
        _service(s, log_result=None).train_profile(profile_id)

    assert calls == [settings.s3_bucket_models, "logged"]


@pytest.mark.parametrize("holdout_r2", [0.013, float("nan")])
def test_first_model_below_minimum_quality_is_not_activated(session, holdout_r2):
    """A model that barely beats the average must not replace LLM scoring."""
    profile_id = _seed_profile(session)
    trainer = _FakeTrainer(holdout_mae=0.1, holdout_r2=holdout_r2)

    with session() as s:
        _service(s, trainer=trainer).train_profile(profile_id)

    with session() as s:
        model = s.scalars(select(MatchModel)).one()
        assert model.status == MatchModelStatus.REJECTED
        assert model.activated_at is None
        assert model.mlflow_run_id is not None


@pytest.mark.parametrize(("changed_labels", "due"), [(0, False), (1, False), (2, True)])
def test_rejected_first_train_retries_after_enough_changed_labels(
    session, monkeypatch, changed_labels, due
):
    """Feedback on scored jobs changes labels without changing their number."""
    monkeypatch.setattr(settings, "matching_drift_min_labels", 2)
    profile_id = _seed_profile(session)
    tried_at = _utcnow() - timedelta(days=1)
    with session() as s:
        s.add(
            MatchModel(
                profile_id=profile_id,
                status=MatchModelStatus.REJECTED,
                feature_extractor="tfidf_structured_v1",
                label_count=_MIN_LABELS,
                trained_at=tried_at,
                created_at=tried_at,
            )
        )
        for index, score in enumerate(s.scalars(select(MatchScore))):
            changed = index < changed_labels
            score.label_updated_at = _utcnow() if changed else tried_at - timedelta(hours=1)
        s.commit()

    with session() as s:
        assert _service(s).due_first_train_profile_ids() == ([profile_id] if due else [])


def test_feedback_labels_counted(session):
    profile_id = _seed_profile(session, feedback_count=2)

    with session() as s:
        _service(s).train_profile(profile_id)

    with session() as s:
        model = s.scalars(select(MatchModel)).one()
        assert model.label_count == _MIN_LABELS
        assert model.feedback_label_count == 2


def test_worse_candidate_rejected_incumbent_stays_active(session):
    profile_id = _seed_profile(session)
    incumbent_id = _add_active_model(session, profile_id)

    with session() as s:
        # incumbent predicts the labels exactly (mae 0); candidate mae 0.5 loses.
        _service(
            s,
            trainer=_FakeTrainer(holdout_mae=0.5),
            load_incumbent=lambda uri: _ConstantPipeline(_LABEL),
        ).train_profile(profile_id)

    with session() as s:
        incumbent = s.get(MatchModel, incumbent_id)
        assert incumbent.status == MatchModelStatus.ACTIVE
        candidate = s.scalars(
            select(MatchModel).where(MatchModel.id != incumbent_id)
        ).one()
        assert candidate.status == MatchModelStatus.REJECTED


def test_better_candidate_retires_incumbent(session):
    profile_id = _seed_profile(session)
    incumbent_id = _add_active_model(session, profile_id)

    with session() as s:
        # incumbent predicts 0.0 against 0.5 labels (mae 0.5); candidate mae 0.0 wins.
        _service(
            s,
            trainer=_FakeTrainer(holdout_mae=0.0),
            load_incumbent=lambda uri: _ConstantPipeline(0.0),
        ).train_profile(profile_id)

    with session() as s:
        incumbent = s.get(MatchModel, incumbent_id)
        assert incumbent.status == MatchModelStatus.RETIRED
        candidate = s.scalars(
            select(MatchModel).where(MatchModel.id != incumbent_id)
        ).one()
        assert candidate.status == MatchModelStatus.ACTIVE
        assert candidate.activated_at is not None


def test_incumbent_load_failure_rejects_candidate(session):
    profile_id = _seed_profile(session)
    incumbent_id = _add_active_model(session, profile_id)

    def _boom(_uri):
        raise RuntimeError("registry unreachable")

    with session() as s:
        _service(s, load_incumbent=_boom).train_profile(profile_id)

    with session() as s:
        incumbent = s.get(MatchModel, incumbent_id)
        assert incumbent.status == MatchModelStatus.ACTIVE
        candidate = s.scalars(
            select(MatchModel).where(MatchModel.id != incumbent_id)
        ).one()
        assert candidate.status == MatchModelStatus.REJECTED


class _ExplodingTrainer:
    """A trainer that raises mid-fit, standing in for a scikit-learn blowup."""

    def __init__(self) -> None:
        self.calls = 0

    def train(self, profile, examples) -> TrainingResult:
        self.calls += 1
        raise RuntimeError("fit diverged")


def test_trainer_exception_rejects_candidate_incumbent_stays_active(session):
    """A training run that raises mid-fit leaves the incumbent ACTIVE and the
    candidate REJECTED (not stuck CANDIDATE), without leaking the exception (M30-T5).
    """
    profile_id = _seed_profile(session)
    incumbent_id = _add_active_model(session, profile_id)
    trainer = _ExplodingTrainer()

    with session() as s:
        # train_profile handles the failure internally; no exception escapes.
        candidate = _service(s, trainer=trainer).train_profile(profile_id)
        assert candidate is not None

    assert trainer.calls == 1
    with session() as s:
        incumbent = s.get(MatchModel, incumbent_id)
        assert incumbent.status == MatchModelStatus.ACTIVE
        candidate = s.scalars(
            select(MatchModel).where(MatchModel.id != incumbent_id)
        ).one()
        assert candidate.status == MatchModelStatus.REJECTED


def test_label_count_short_circuits_without_training(session):
    profile_id = _seed_profile(session, score_count=_MIN_LABELS - 1)
    trainer = _FakeTrainer(holdout_mae=0.1)

    with session() as s:
        _service(s, trainer=trainer).train_profile(profile_id)

    assert trainer.calls == 0
    with session() as s:
        model = s.scalars(select(MatchModel)).one()
        assert model.status == MatchModelStatus.REJECTED
        assert model.mlflow_run_id is None


def test_duplicate_guard_blocks_second_train(session):
    profile_id = _seed_profile(session)

    with session() as s:
        s.add(
            MatchModel(
                profile_id=profile_id,
                status=MatchModelStatus.CANDIDATE,
                feature_extractor="tfidf_structured_v1",
                created_at=_utcnow(),
            )
        )
        s.commit()

    trainer = _FakeTrainer(holdout_mae=0.1)
    with session() as s:
        result = _service(s, trainer=trainer).train_profile(profile_id)
        assert result is None

    assert trainer.calls == 0
    with session() as s:
        assert s.scalars(select(MatchModel)).one().status == MatchModelStatus.CANDIDATE


def test_stale_candidate_ages_out_of_guard(session):
    profile_id = _seed_profile(session)

    with session() as s:
        s.add(
            MatchModel(
                profile_id=profile_id,
                status=MatchModelStatus.CANDIDATE,
                feature_extractor="tfidf_structured_v1",
                created_at=_utcnow() - timedelta(hours=2),
            )
        )
        s.commit()

    with session() as s:
        candidate = _service(s).train_profile(profile_id)
        assert candidate is not None

    with session() as s:
        statuses = {m.status for m in s.scalars(select(MatchModel)).all()}
        assert MatchModelStatus.ACTIVE in statuses


def test_first_train_trigger_enqueues_due_profile(session):
    import app.workers.matching_tasks as mt

    profile_id = _seed_profile(session)
    enqueued_trains: list[uuid.UUID] = []

    mt.dispatch_match_scoring_callable(
        session_factory=session,
        enqueue_score=lambda _id: None,
        enqueue_train=enqueued_trains.append,
    )

    assert enqueued_trains == [profile_id]


def test_first_train_trigger_skips_profile_with_active_model(session):
    import app.workers.matching_tasks as mt

    profile_id = _seed_profile(session)
    _add_active_model(session, profile_id)
    enqueued_trains: list[uuid.UUID] = []

    mt.dispatch_match_scoring_callable(
        session_factory=session,
        enqueue_score=lambda _id: None,
        enqueue_train=enqueued_trains.append,
    )

    assert enqueued_trains == []


def test_first_train_trigger_skips_below_label_floor(session):
    import app.workers.matching_tasks as mt

    profile_id = _seed_profile(session, score_count=_MIN_LABELS - 1)
    enqueued_trains: list[uuid.UUID] = []

    mt.dispatch_match_scoring_callable(
        session_factory=session,
        enqueue_score=lambda _id: None,
        enqueue_train=enqueued_trains.append,
    )

    assert enqueued_trains == []
    assert profile_id  # seeded, just below the floor


def test_first_train_trigger_skips_young_candidate(session):
    import app.workers.matching_tasks as mt

    profile_id = _seed_profile(session)
    with session() as s:
        s.add(
            MatchModel(
                profile_id=profile_id,
                status=MatchModelStatus.CANDIDATE,
                feature_extractor="tfidf_structured_v1",
                created_at=_utcnow(),
            )
        )
        s.commit()
    enqueued_trains: list[uuid.UUID] = []

    mt.dispatch_match_scoring_callable(
        session_factory=session,
        enqueue_score=lambda _id: None,
        enqueue_train=enqueued_trains.append,
    )

    assert enqueued_trains == []
