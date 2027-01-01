"""End-to-end M30-T5 test driving the whole matching loop with fakes.

Exercises every source transition the loop is supposed to make, on a freshly
migrated throwaway Postgres db, with lowered thresholds so a handful of rows
cross each gate:

    seed finalized profile + clusters
      -> dispatch + ``score_match`` (fake LLM)         => source=llm labels
      -> first-train trigger fires, model activates     => MatchModel ACTIVE
      -> dispatch + ``score_match`` (fake predictor)    => source=model scores
      -> user feedback on model rows                    => source=feedback
      -> ``matching_maintenance`` drift check + trickle => retrain + re-label
      -> ``rescore_match_llm`` on trickle picks         => source=llm again

The invariant locked in alongside the transitions: a feedback-bearing row keeps
its ``feedback`` score and ``source`` untouched through training, the drift
retrain, and the trickle — feedback is never overwritten by any downstream stage.

All model calls are fakes (no real LLM, no scikit-learn fit, no tracking server):
the LLM client is monkeypatched to :class:`DeterministicFakeCompletionClient`,
and the trainer / MLflow log+load / predictor are injected through the task
entrypoints. Runs inside the dev compose ``api`` container via
``make test-integration`` (gated by ``integration_env_or_skip``); skips cleanly
elsewhere.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from _matching_support import (
    ASSESSMENT as _ASSESSMENT,
    EXPECTED_SCORE as _EXPECTED_SCORE,
    make_cluster as _make_cluster,
    make_profile as _make_profile,
    utcnow as _utcnow,
)

pytestmark = pytest.mark.usefixtures("integration_env_or_skip")

# Lowered gates: a few rows cross each threshold instead of 100 / 25 / 10.
_MIN_LABELS = 3
_DRIFT_MIN = 2
_TRICKLE_BUDGET = 5

# A low-confidence model prediction (abs(0.55 - 0.5) = 0.05) so the model rows
# are the trickle's least-confident picks; feeding one back diverges from it by
# 0.55 > the 0.15 drift delta.
_MODEL_SCORE = Decimal("0.550")
_FIT_FEATURES = {
    "skills": 1.0,
    "experience": 0.5,
    "languages": 0.5,
    "location_remote": 0.5,
    "education": 0.5,
    "salary_fit": 0.5,
}


@pytest.fixture(scope="module")
def session_factory(throwaway_db):
    engine = throwaway_db("_matching_loop_e2e")
    return sessionmaker(
        bind=engine, future=True, autoflush=False, expire_on_commit=False
    )


@pytest.fixture(autouse=True)
def _lowered_thresholds(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "matching_min_training_labels", _MIN_LABELS)
    monkeypatch.setattr(settings, "matching_drift_min_labels", _DRIFT_MIN)
    monkeypatch.setattr(settings, "matching_trickle_daily_budget", _TRICKLE_BUDGET)


class _ConstantPipeline:
    """A stand-in MatchPipeline whose raw prediction is a fixed value."""

    def __init__(self, value: float) -> None:
        self._value = value

    def predict_raw(self, jobs) -> np.ndarray:
        return np.full(len(jobs), self._value, dtype=float)


class _FakePredictor:
    """A stand-in MatchPredictor returning a fixed low-confidence prediction."""

    def predict(self, _job):
        from opencareerbazaar_matching import MatchPrediction

        return MatchPrediction(score=_MODEL_SCORE, subscores=dict(_FIT_FEATURES))


class _FakeTrainer:
    """Return a canned winning :class:`TrainingResult` (holdout_mae 0.0, R² 1.0)."""

    def train(self, _profile, examples):
        from opencareerbazaar_matching import TrainingResult

        holdout = tuple(examples[:2])
        return TrainingResult(
            pipeline=_ConstantPipeline(0.5),
            holdout_mae=0.0,
            holdout_r2=1.0,
            n_train=len(examples) - len(holdout),
            n_holdout=len(holdout),
            holdout=holdout,
        )


def _fake_log_result(*_args, **_kwargs):
    from opencareerbazaar_matching import LoggedModel

    run_id = f"run-{uuid.uuid4().hex[:8]}"
    return LoggedModel(run_id=run_id, model_uri=f"runs:/{run_id}/model/pipeline.pkl")


def _training_service_factory(session):
    """A service whose trainer, MLflow log/load are fakes — no real fit/registry."""
    from app.services.matching import MatchTrainingService

    return MatchTrainingService(
        session,
        trainer=_FakeTrainer(),
        log_result=_fake_log_result,
        load_incumbent=lambda _uri: _ConstantPipeline(0.0),
    )


def _seed(session_factory, base: datetime) -> dict[str, object]:
    """Seed a finalized profile plus first-train and model-scored cluster groups.

    ``train`` clusters get completed enhancement now (dispatched + LLM-scored
    first); ``model`` clusters are created but only enhanced later, in the stage
    that exercises model takeover.
    """
    from app.models.documents import ProfileStatus
    from app.models.enhancement import EnhancerJob, EnhancerJobStatus

    with session_factory() as s:
        profile = _make_profile(s, status=ProfileStatus.FINALIZED, name="Main")
        s.flush()

        train_clusters = [_make_cluster(f"train role {i}") for i in range(_MIN_LABELS)]
        model_clusters = [_make_cluster(f"model role {i}") for i in range(4)]
        s.add_all([*train_clusters, *model_clusters])
        s.flush()

        for offset, cluster in enumerate(train_clusters):
            s.add(
                EnhancerJob(
                    cluster_id=cluster.id,
                    status=EnhancerJobStatus.COMPLETED.value,
                    completed_at=base + timedelta(seconds=offset),
                )
            )
        s.commit()
        return {
            "profile": profile.id,
            "user": profile.user_id,
            "train": [c.id for c in train_clusters],
            "model": [c.id for c in model_clusters],
        }


def _enhance(session_factory, cluster_ids, completed_at: datetime) -> None:
    from app.models.enhancement import EnhancerJob, EnhancerJobStatus

    with session_factory() as s:
        for offset, cluster_id in enumerate(cluster_ids):
            s.add(
                EnhancerJob(
                    cluster_id=cluster_id,
                    status=EnhancerJobStatus.COMPLETED.value,
                    completed_at=completed_at + timedelta(seconds=offset),
                )
            )
        s.commit()


def test_full_matching_loop_survives_every_stage(session_factory, monkeypatch):
    import app.workers.matching_tasks as mt
    from app.models.matching import (
        MatchFeedback,
        MatchModel,
        MatchModelStatus,
        MatchScore,
        MatchScoreSource,
    )
    from app.services.matching.feedback_service import MatchFeedbackService
    from opencareerbazaar_llm_gateway import DeterministicFakeCompletionClient

    monkeypatch.setattr(
        mt,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response=_ASSESSMENT),
    )

    base = _utcnow()
    ids = _seed(session_factory, base)
    profile_id = ids["profile"]

    # --- Stage 1: dispatch + LLM scoring => source=llm labels. -------------
    first_trains: list[uuid.UUID] = []
    job_ids = mt.dispatch_match_scoring_callable(
        session_factory=session_factory,
        enqueue_score=lambda _id: None,
        enqueue_train=first_trains.append,
    )
    assert first_trains == []  # no labels yet => no first-train
    for job_id in job_ids:
        mt.score_match_callable(str(job_id), session_factory=session_factory)

    with session_factory() as s:
        llm_scores = s.scalars(
            select(MatchScore).where(MatchScore.profile_id == profile_id)
        ).all()
        assert len(llm_scores) == _MIN_LABELS
        assert all(r.source == MatchScoreSource.LLM for r in llm_scores)

    # --- Stage 2: first-train trigger fires; the model activates. ----------
    due_trains: list[uuid.UUID] = []
    mt.dispatch_match_scoring_callable(
        session_factory=session_factory,
        enqueue_score=lambda _id: None,
        enqueue_train=due_trains.append,
    )
    assert due_trains == [profile_id]
    mt.train_match_model_callable(
        str(profile_id),
        session_factory=session_factory,
        service_factory=_training_service_factory,
    )
    with session_factory() as s:
        active = s.scalars(
            select(MatchModel).where(
                MatchModel.profile_id == profile_id,
                MatchModel.status == MatchModelStatus.ACTIVE,
            )
        ).one()
        first_model_id = active.id
        assert active.mlflow_model_uri

    # --- Stage 3: new scoring goes through the model => source=model. ------
    _enhance(session_factory, ids["model"], base + timedelta(seconds=100))
    model_jobs = mt.dispatch_match_scoring_callable(
        session_factory=session_factory,
        enqueue_score=lambda _id: None,
        enqueue_train=lambda _id: None,
    )
    for job_id in model_jobs:
        mt.score_match_callable(
            str(job_id),
            session_factory=session_factory,
            load_predictor=lambda _mid, _uri: _FakePredictor(),
        )
    with session_factory() as s:
        model_scores = {
            row.cluster_id: row
            for row in s.scalars(
                select(MatchScore).where(
                    MatchScore.profile_id == profile_id,
                    MatchScore.source == MatchScoreSource.MODEL,
                )
            ).all()
        }
        assert set(model_scores) == set(ids["model"])
        assert all(r.model_version_id == first_model_id for r in model_scores.values())

    feedback_clusters = ids["model"][:2]
    trickle_clusters = ids["model"][2:]

    # --- Stage 4: user feedback flips two model rows => source=feedback. ---
    with session_factory() as s:
        service = MatchFeedbackService(s, ids["user"])
        for cluster_id in feedback_clusters:
            service.set_feedback(profile_id, cluster_id, MatchFeedback.DOWN)

    with session_factory() as s:
        feedback_rows = s.scalars(
            select(MatchScore).where(
                MatchScore.profile_id == profile_id,
                MatchScore.source == MatchScoreSource.FEEDBACK,
            )
        ).all()
        assert {r.cluster_id for r in feedback_rows} == set(feedback_clusters)
        for row in feedback_rows:
            assert row.score == Decimal("0.000")
            assert row.feedback == MatchFeedback.DOWN
            # The model's prediction at label time is captured (a drift datapoint).
            assert row.model_predicted == _MODEL_SCORE

    # --- Stage 5: maintenance tick => divergent feedback triggers a retrain,
    # and the trickle re-labels the remaining least-confident model rows. ---
    drift_trains: list[uuid.UUID] = []
    trickle_rescores: list[uuid.UUID] = []
    drifted = mt.matching_maintenance_callable(
        session_factory=session_factory,
        enqueue_train=drift_trains.append,
        enqueue_rescore=trickle_rescores.append,
    )
    assert drifted == [profile_id]
    assert drift_trains == [profile_id]

    with session_factory() as s:
        expected_trickle = {
            row.id
            for row in s.scalars(
                select(MatchScore).where(
                    MatchScore.profile_id == profile_id,
                    MatchScore.cluster_id.in_(trickle_clusters),
                )
            ).all()
        }
    # The trickle picks only feedback-free model rows — never the fed-back ones.
    assert set(trickle_rescores) == expected_trickle

    mt.train_match_model_callable(
        str(profile_id),
        session_factory=session_factory,
        service_factory=_training_service_factory,
    )
    for score_id in trickle_rescores:
        mt.rescore_match_llm_callable(str(score_id), session_factory=session_factory)

    # --- Final: the retrain activated a fresh model, the trickle re-labelled
    # its picks back to LLM (prediction preserved), and the feedback rows are
    # byte-for-byte the values stage 4 wrote — untouched by every later stage. -
    with session_factory() as s:
        active_count = s.execute(
            select(func.count())
            .select_from(MatchModel)
            .where(
                MatchModel.profile_id == profile_id,
                MatchModel.status == MatchModelStatus.ACTIVE,
            )
        ).scalar_one()
        assert active_count == 1
        retired = s.scalars(
            select(MatchModel).where(MatchModel.id == first_model_id)
        ).one()
        assert retired.status == MatchModelStatus.RETIRED

        relabelled = s.scalars(
            select(MatchScore).where(
                MatchScore.profile_id == profile_id,
                MatchScore.cluster_id.in_(trickle_clusters),
            )
        ).all()
        for row in relabelled:
            assert row.source == MatchScoreSource.LLM
            assert row.score == _EXPECTED_SCORE
            assert row.model_predicted == _MODEL_SCORE  # preserved drift datapoint
            assert row.model_version_id is None

        surviving = s.scalars(
            select(MatchScore).where(
                MatchScore.profile_id == profile_id,
                MatchScore.cluster_id.in_(feedback_clusters),
            )
        ).all()
        assert {r.cluster_id for r in surviving} == set(feedback_clusters)
        for row in surviving:
            assert row.source == MatchScoreSource.FEEDBACK
            assert row.score == Decimal("0.000")
            assert row.feedback == MatchFeedback.DOWN
            assert row.model_predicted == _MODEL_SCORE
