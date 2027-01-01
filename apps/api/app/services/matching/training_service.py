"""MatchTrainingService: assemble labels, train, gate against the incumbent.

One training run (spec M29-T4) moves a ``match_models`` row through its
lifecycle:

1. **Duplicate-train guard.** The ``CANDIDATE`` row is inserted and committed
   at the start of the run; a run finding another candidate younger than
   :data:`CANDIDATE_GUARD_WINDOW` skips instead. A crashed run leaves a stale
   candidate that simply ages out of the window; every handled failure marks
   its candidate ``REJECTED``.
2. **Labels.** Every ``match_scores`` row of the profile becomes one training
   example — ``label = score``, ``is_feedback = (source = feedback OR feedback
   IS NOT NULL)``. Fewer than ``matching_min_training_labels`` labels rejects
   the candidate without training.
3. **Training.** The injected trainer (default
   :class:`~opencareerbazaar_matching.RidgeMatchTrainer` weighted by
   ``matching_feedback_sample_weight``) fits on app-built ``ProfileDoc`` /
   ``JobDoc`` projections.
4. **MLflow.** The run is always logged — rejected candidates keep their
   ``mlflow_run_id`` / metrics for later analysis.
5. **Quality gate.** A candidate below ``matching_min_holdout_r2`` is
   ``REJECTED`` outright. The incumbent ``ACTIVE`` model (when one exists) is
   loaded and evaluated on the candidate's own holdout; the candidate wins iff
   ``candidate_mae <= incumbent_mae + matching_retrain_mae_tolerance``. The
   loser is ``REJECTED``.
6. **Activation** is transactional: incumbent ``ACTIVE → RETIRED`` is flushed
   before the candidate turns ``ACTIVE`` (the partial unique index allows only
   one active row per profile, and the uniqueness check is per statement), and
   both share one commit.

The MLflow calls (log + load) and the trainer are injected so tests run the
full lifecycle without scikit-learn fits or a tracking server. Model-load
failure during the gate is deliberately *not* swallowed: it rejects the
candidate and keeps the incumbent — a registry outage must never activate an
ungated model.

``due_first_train_profile_ids`` is the first-train trigger read by the
dispatch tick (M27-T6): finalized profiles with a stored filter, no active
model, no candidate inside the guard window, at least
``matching_min_training_labels`` scores, and more scores than the last trained
candidate that was rejected had (the same labels would only fail again). Retrains are drift-driven (M30).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Protocol, Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.models import documents as doc_models
from app.models.cluster import JobCluster
from app.models.matching import (
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
    ProfileMatchFilter,
)
from app.schemas.clusters import ClusterFilters
from app.services.matching.docs import build_job_doc, build_profile_doc
from app.services.object_storage import build_s3_client, ensure_bucket
from opencareerbazaar_documents import ProfileData
from opencareerbazaar_matching import (
    EXTRACTOR_NAME,
    LoggedModel,
    MatchPipeline,
    ProfileDoc,
    RidgeMatchTrainer,
    TrainingExample,
    TrainingResult,
    evaluate_mae,
    load_pipeline,
    log_training_result,
)
from opencareerbazaar_shared.logging import get_logger

log = get_logger("matching", "general")

CANDIDATE_GUARD_WINDOW = timedelta(hours=1)


class TrainingTargetMissingError(RuntimeError):
    """A row the training run depends on (profile version, filter) has vanished."""


class MatchTrainer(Protocol):
    """The trainer seam: fit a profile's labelled jobs into a scored pipeline."""

    def train(
        self, profile: ProfileDoc, examples: Sequence[TrainingExample]
    ) -> TrainingResult:
        ...


LogResult = Callable[..., LoggedModel]
LoadPipeline = Callable[[str], MatchPipeline]


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _default_trainer() -> RidgeMatchTrainer:
    return RidgeMatchTrainer(
        feedback_sample_weight=settings.matching_feedback_sample_weight
    )


def _default_log_result(
    result: TrainingResult,
    *,
    extractor_name: str,
    label_count: int,
    feedback_label_count: int,
) -> LoggedModel:
    ensure_bucket(build_s3_client(), settings.s3_bucket_models, log)
    return log_training_result(
        result,
        extractor_name=extractor_name,
        label_count=label_count,
        feedback_label_count=feedback_label_count,
        tracking_uri=settings.mlflow_tracking_uri,
    )


def _default_load_pipeline(model_uri: str) -> MatchPipeline:
    return load_pipeline(model_uri, tracking_uri=settings.mlflow_tracking_uri)


class MatchTrainingService:
    """Train, gate, and activate one profile's match model (see module docs)."""

    def __init__(
        self,
        session: Session,
        *,
        trainer: MatchTrainer | None = None,
        log_result: LogResult | None = None,
        load_incumbent: LoadPipeline | None = None,
    ) -> None:
        self._s = session
        self._trainer = trainer or _default_trainer()
        self._log_result = log_result or _default_log_result
        self._load_incumbent = load_incumbent or _default_load_pipeline

    def train_profile(self, profile_id: uuid.UUID) -> MatchModel | None:
        """Run one training attempt; returns the candidate row or ``None`` on skip.

        Every handled failure (too few labels, vanished dependencies, trainer
        or registry errors, a lost quality gate) leaves the returned row
        ``REJECTED``; only winning the gate leaves it ``ACTIVE``.
        """
        candidate = self._insert_candidate_unless_guarded(profile_id)
        if candidate is None:
            return None
        try:
            self._run(candidate)
        except Exception as exc:  # noqa: BLE001
            self._s.rollback()
            self._reject(candidate)
            self._s.commit()
            log.error(
                "match model training failed, candidate rejected",
                profile_id=str(profile_id),
                model_id=str(candidate.id),
                error_type=type(exc).__name__,
                exc=exc,
            )
        return candidate

    def due_first_train_profile_ids(self) -> list[uuid.UUID]:
        """Profiles whose first model training should be enqueued now.

        After a rejected model, training is tried again once as many labels are
        new or changed as a retrain needs (``matching_drift_min_labels``).
        """
        guard_cutoff = _utcnow() - CANDIDATE_GUARD_WINDOW
        has_active_model = (
            select(MatchModel.id)
            .where(
                MatchModel.profile_id == doc_models.UserProfile.id,
                MatchModel.status == MatchModelStatus.ACTIVE,
            )
            .exists()
        )
        has_young_candidate = (
            select(MatchModel.id)
            .where(
                MatchModel.profile_id == doc_models.UserProfile.id,
                MatchModel.status == MatchModelStatus.CANDIDATE,
                MatchModel.created_at > guard_cutoff,
            )
            .exists()
        )
        label_count = (
            select(func.count(MatchScore.id))
            .where(MatchScore.profile_id == doc_models.UserProfile.id)
            .scalar_subquery()
        )
        last_rejected_at = (
            select(func.max(MatchModel.trained_at))
            .where(
                MatchModel.profile_id == doc_models.UserProfile.id,
                MatchModel.status == MatchModelStatus.REJECTED,
            )
            .correlate(doc_models.UserProfile)
            .scalar_subquery()
        )
        labels_since_rejection = (
            select(func.count(MatchScore.id))
            .where(
                MatchScore.profile_id == doc_models.UserProfile.id,
                MatchScore.label_updated_at > last_rejected_at,
            )
            .correlate(doc_models.UserProfile)
            .scalar_subquery()
        )
        stmt = (
            select(doc_models.UserProfile.id)
            .join(
                ProfileMatchFilter,
                ProfileMatchFilter.profile_id == doc_models.UserProfile.id,
            )
            .where(
                doc_models.UserProfile.status == doc_models.ProfileStatus.FINALIZED,
                doc_models.UserProfile.deleted_at.is_(None),
                ~has_active_model,
                ~has_young_candidate,
                label_count >= settings.matching_min_training_labels,
                or_(
                    last_rejected_at.is_(None),
                    labels_since_rejection >= settings.matching_drift_min_labels,
                ),
            )
        )
        return list(self._s.scalars(stmt).all())

    def _insert_candidate_unless_guarded(
        self, profile_id: uuid.UUID
    ) -> MatchModel | None:
        guard_cutoff = _utcnow() - CANDIDATE_GUARD_WINDOW
        young_candidate = self._s.scalars(
            select(MatchModel.id).where(
                MatchModel.profile_id == profile_id,
                MatchModel.status == MatchModelStatus.CANDIDATE,
                MatchModel.created_at > guard_cutoff,
            )
        ).first()
        if young_candidate is not None:
            log.info(
                "match model training skipped: candidate already in flight",
                profile_id=str(profile_id),
                model_id=str(young_candidate),
            )
            return None
        candidate = MatchModel(
            profile_id=profile_id,
            status=MatchModelStatus.CANDIDATE,
            feature_extractor=EXTRACTOR_NAME,
        )
        self._s.add(candidate)
        self._s.commit()
        return candidate

    def _run(self, candidate: MatchModel) -> None:
        profile_id = candidate.profile_id
        examples = self._assemble_examples(profile_id)
        candidate.label_count = len(examples)
        candidate.feedback_label_count = sum(1 for e in examples if e.is_feedback)

        if len(examples) < settings.matching_min_training_labels:
            self._reject(candidate)
            self._s.commit()
            log.info(
                "match model training rejected: not enough labels",
                profile_id=str(profile_id),
                model_id=str(candidate.id),
                labels=len(examples),
                required=settings.matching_min_training_labels,
            )
            return

        profile_doc = self._build_profile_doc(profile_id)
        result = self._trainer.train(profile_doc, examples)
        logged = self._log_result(
            result,
            extractor_name=candidate.feature_extractor,
            label_count=candidate.label_count,
            feedback_label_count=candidate.feedback_label_count,
        )
        candidate.mlflow_run_id = logged.run_id
        candidate.mlflow_model_uri = logged.model_uri
        candidate.holdout_mae = Decimal(str(result.holdout_mae))
        candidate.holdout_r2 = Decimal(str(result.holdout_r2))
        candidate.trained_at = _utcnow()

        self._gate_and_activate(candidate, result)
        self._s.commit()

    def _gate_and_activate(self, candidate: MatchModel, result: TrainingResult) -> None:
        # ``not >=`` also rejects the NaN R² of a one-example holdout.
        if not result.holdout_r2 >= settings.matching_min_holdout_r2:
            self._reject(candidate)
            log.info(
                "match model candidate below minimum quality",
                profile_id=str(candidate.profile_id),
                model_id=str(candidate.id),
                holdout_r2=result.holdout_r2,
                required=settings.matching_min_holdout_r2,
            )
            return

        incumbent = self._s.scalars(
            select(MatchModel).where(
                MatchModel.profile_id == candidate.profile_id,
                MatchModel.status == MatchModelStatus.ACTIVE,
            )
        ).first()

        incumbent_mae: float | None = None
        if incumbent is not None and incumbent.mlflow_model_uri is not None:
            incumbent_pipeline = self._load_incumbent(incumbent.mlflow_model_uri)
            incumbent_mae = evaluate_mae(incumbent_pipeline, result.holdout)
        elif incumbent is not None:
            log.warn(
                "active match model has no artifact uri, treating as absent",
                profile_id=str(candidate.profile_id),
                model_id=str(incumbent.id),
            )

        if incumbent_mae is not None and result.holdout_mae > (
            incumbent_mae + settings.matching_retrain_mae_tolerance
        ):
            self._reject(candidate)
            log.info(
                "match model candidate lost quality gate",
                profile_id=str(candidate.profile_id),
                model_id=str(candidate.id),
                candidate_mae=result.holdout_mae,
                incumbent_mae=incumbent_mae,
            )
            return

        if incumbent is not None:
            incumbent.status = MatchModelStatus.RETIRED
            self._s.flush()
        candidate.status = MatchModelStatus.ACTIVE
        candidate.activated_at = _utcnow()
        log.info(
            "match model activated",
            profile_id=str(candidate.profile_id),
            model_id=str(candidate.id),
            candidate_mae=result.holdout_mae,
            incumbent_mae=incumbent_mae,
            retired_model_id=None if incumbent is None else str(incumbent.id),
        )

    def _assemble_examples(self, profile_id: uuid.UUID) -> list[TrainingExample]:
        rows = self._s.execute(
            select(MatchScore, JobCluster)
            .join(JobCluster, JobCluster.id == MatchScore.cluster_id)
            .where(MatchScore.profile_id == profile_id)
            .options(
                selectinload(JobCluster.languages), selectinload(JobCluster.locations)
            )
        ).all()
        return [
            TrainingExample(
                job=build_job_doc(cluster),
                label=float(score.score),
                is_feedback=(
                    score.source == MatchScoreSource.FEEDBACK
                    or score.feedback is not None
                ),
            )
            for score, cluster in rows
        ]

    def _build_profile_doc(self, profile_id: uuid.UUID) -> ProfileDoc:
        version = self._s.scalars(
            select(doc_models.ProfileVersion)
            .where(doc_models.ProfileVersion.profile_id == profile_id)
            .order_by(doc_models.ProfileVersion.version.desc())
            .limit(1)
        ).first()
        if version is None:
            raise TrainingTargetMissingError(
                f"profile {profile_id} has no version data"
            )
        filter_row = self._s.scalars(
            select(ProfileMatchFilter).where(
                ProfileMatchFilter.profile_id == profile_id
            )
        ).first()
        if filter_row is None:
            raise TrainingTargetMissingError(
                f"match filter for profile {profile_id} not found"
            )
        return build_profile_doc(
            ProfileData.model_validate(version.data),
            ClusterFilters.model_validate(filter_row.filters),
        )

    def _reject(self, candidate: MatchModel) -> None:
        candidate.status = MatchModelStatus.REJECTED


__all__ = [
    "CANDIDATE_GUARD_WINDOW",
    "MatchTrainer",
    "MatchTrainingService",
    "TrainingTargetMissingError",
]
