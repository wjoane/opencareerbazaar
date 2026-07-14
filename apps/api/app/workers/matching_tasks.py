"""Celery tasks for the matching pipeline: LLM scoring (M27) and training (M29).

``score_match`` consumes one ``match_scoring_jobs`` outbox row (its ``id`` is
the task's single string argument) and produces exactly one ``match_scores``
row for the ``(profile, cluster)`` pair. The LLM judge lives in
``packages/matching`` (:class:`LlmMatchScorer`); this task only wires it to
the ORM, the settings, and the outbox lifecycle. ``train_match_model`` runs
one per-profile training attempt through :class:`MatchTrainingService`; the
first-train trigger inside the dispatch tick enqueues it.

Model takeover (M29-T5): once a profile has an ``ACTIVE`` ``match_models``
row, ``score_match`` scores with its :class:`MatchPredictor` (loaded through
the bounded per-process :class:`PredictorCache`) instead of the LLM. Model
rows carry ``source=model``, ``model_version_id``, and the six code-computed
fit-features as ``subscores`` (not LLM judgments — documented caveat); the
rationale and prompt fields stay NULL. A predictor that fails to load (MLflow
or MinIO outage) logs a warning and falls back to the LLM path — a registry
outage must not poison the scoring queue.

Failure policy mirrors :mod:`app.workers.enhancement_tasks`:

- **Permanent** (mark the outbox row failed/skipped, *no* re-raise, so Celery
  does not autoretry a deterministic failure): a vanished profile/cluster/filter
  row, a profile that is not ``FINALIZED`` (→ ``skipped``), a
  :class:`MatchScoringParseError` (unparseable/invalid LLM output), or a
  :class:`NoScorableDimensionsError` (every dimension the job stated was null).
- **Transient** (mark failed and re-raise): any other error — e.g. a gateway
  timeout or 5xx. Celery autoretries; exhausted retries are redriven by the
  periodic outbox drain.

User feedback is never overwritten: if the existing ``match_scores`` row already
carries ``feedback``, the outbox row is completed as ``skipped`` and the score is
left untouched.

The write is atomic: the ``match_scores`` upsert and the outbox row's
``completed`` transition share one commit. The upsert reads the existing row
first (needed anyway for the feedback guard) and updates it in place or inserts a
new one — a dialect-agnostic upsert that works identically on PostgreSQL and the
sqlite test schema. Only one outbox row exists per pair (``UNIQUE`` constraint),
so no concurrent-insert race is possible.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Callable

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.models import documents as doc_models, matching as matching_models
from app.models.cluster import JobCluster
from app.services.matching.dispatch import MatchScoringDispatchService
from app.services.matching.docs import build_job_doc
from app.services.matching.maintenance_service import MatchMaintenanceService
from app.services.matching.model_cache import PredictorCache
from app.services.matching.training_service import MatchTrainingService
from app.services.matching.weights import build_match_weights
from app.workers.celery_app import celery_app
from jobfitengine_documents import ProfileData
from jobfitengine_llm_gateway import LiteLLMCompletionClient
from jobfitengine_matching import (
    LlmMatchScore,
    LlmMatchScorer,
    MatchPrediction,
    MatchPredictor,
    MatchScoringParseError,
    NoScorableDimensionsError,
    compute_overall,
    redact_profile,
)
from jobfitengine_shared.logging import get_logger

log = get_logger("matching", "general")

# One predictor cache per worker process; keyed by match_models.id, so a
# retrain (which activates a *new* row) can never serve a stale artifact.
_predictor_cache = PredictorCache(settings.matching_model_cache_size)

LoadPredictor = Callable[[uuid.UUID, str], MatchPredictor]


def _load_predictor_cached(model_id: uuid.UUID, model_uri: str) -> MatchPredictor:
    return _predictor_cache.get(model_id, model_uri)


class _TargetMissing(RuntimeError):
    """A row the scoring task depends on has vanished.

    Permanent: retrying cannot resurrect a deleted profile, cluster, filter, or
    profile-version row, so the outbox row is marked failed without a Celery
    retry (mirrors the enhancement task's ``_TargetMissing`` handling).
    """


# Deterministic failures: re-running with the same inputs fails identically, so
# the outbox row is marked failed without re-raising (Celery would only burn its
# retries on the same error).
_PERMANENT_ERRORS = (_TargetMissing, MatchScoringParseError, NoScorableDimensionsError)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _build_completion_client() -> LiteLLMCompletionClient:
    return LiteLLMCompletionClient(
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_master_key,
        timeout_seconds=settings.llm_completion_timeout_seconds,
    )


def _scoring_model() -> str:
    return settings.matching_llm_model or settings.default_chat_model


def _enum_value(value: Enum | None) -> str | None:
    return None if value is None else value.value


def _decimal_to_float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _cluster_to_json(cluster: JobCluster) -> dict[str, Any]:
    """Project a cluster into the JSON-serializable job document the LLM sees.

    ``description_plain`` is truncated to ``matching_job_description_max_chars``;
    ``Decimal`` and enum columns are coerced to plain floats/strings so the
    document round-trips through :func:`json.dumps` in the scorer.
    """
    description = cluster.description_plain or ""
    return {
        "title": cluster.title,
        "description": description[: settings.matching_job_description_max_chars],
        "employment_type": _enum_value(cluster.employment_type),
        "contract_term": _enum_value(cluster.contract_term),
        "seniority": _enum_value(cluster.seniority),
        "remote_policy": _enum_value(cluster.remote_policy),
        "work_from_anywhere": _enum_value(cluster.work_from_anywhere),
        "visa_sponsorship": _enum_value(cluster.visa_sponsorship),
        "salary_min": _decimal_to_float(cluster.salary_min),
        "salary_max": _decimal_to_float(cluster.salary_max),
        "salary_currency": cluster.salary_currency,
        "salary_period": _enum_value(cluster.salary_period),
        "experience_min_years": _decimal_to_float(cluster.experience_min_years),
        "experience_max_years": _decimal_to_float(cluster.experience_max_years),
        "education_min": _enum_value(cluster.education_min),
        "skills": list(cluster.skills or []),
        "languages": [
            {
                "language_iso639_1": lang.language_iso639_1,
                "level": _enum_value(lang.level),
                "requirement": _enum_value(lang.requirement),
            }
            for lang in cluster.languages
        ],
        "locations": [
            {
                "country_iso2": loc.country_iso2,
                "region": loc.region,
                "city": loc.city,
            }
            for loc in cluster.locations
        ],
    }


def _latest_profile_data(s: Session, profile_id: uuid.UUID) -> ProfileData:
    version = s.scalars(
        select(doc_models.ProfileVersion)
        .where(doc_models.ProfileVersion.profile_id == profile_id)
        .order_by(desc(doc_models.ProfileVersion.version))
        .limit(1)
    ).first()
    if version is None:
        raise _TargetMissing(f"profile {profile_id} has no version data")
    return ProfileData.model_validate(version.data)


def _score_with_llm(
    *, profile_json: dict[str, Any], job_json: dict[str, Any], model: str
) -> LlmMatchScore:
    with _build_completion_client() as client:
        scorer = LlmMatchScorer(
            completion_client=client,
            model=model,
            timeout_seconds=settings.llm_completion_timeout_seconds,
        )
        return scorer.score(profile=profile_json, job=job_json)


def _run_llm_scorer(
    s: Session, profile_id: uuid.UUID, cluster: JobCluster
) -> tuple[LlmMatchScore, Decimal]:
    """Judge one ``(profile, cluster)`` pair with the LLM and collapse to overall.

    The single LLM scoring path shared by the ``score_match`` worker (no-active-
    model branch) and the ``rescore_match_llm`` trickle: redact the latest profile
    version, score it against the cluster JSON, and compute the weighted overall.
    Raises :class:`_TargetMissing` when the profile has no version data and the
    scorer's permanent errors (``MatchScoringParseError`` /
    ``NoScorableDimensionsError``) unchanged.
    """
    profile_json = redact_profile(_latest_profile_data(s, profile_id))
    result = _score_with_llm(
        profile_json=profile_json,
        job_json=_cluster_to_json(cluster),
        model=_scoring_model(),
    )
    overall = compute_overall(result.assessment.subscores, build_match_weights())
    return result, overall


def _begin_attempt(job: matching_models.MatchScoringJob) -> None:
    job.status = matching_models.MatchScoringJobStatus.IN_PROGRESS
    job.started_at = _utcnow()
    job.attempts = (job.attempts or 0) + 1
    job.last_error = None
    job.completed_at = None


def _mark_failed(job: matching_models.MatchScoringJob, exc: Exception) -> None:
    job.status = matching_models.MatchScoringJobStatus.FAILED
    job.last_error = str(exc)[:1000]
    job.completed_at = _utcnow()


def _mark_skipped(job: matching_models.MatchScoringJob) -> None:
    job.status = matching_models.MatchScoringJobStatus.SKIPPED
    job.completed_at = _utcnow()


def _apply_score(
    score: matching_models.MatchScore, result: LlmMatchScore, overall: Decimal, now: datetime
) -> None:
    """Write an LLM-path score. An LLM score is a training label, so it stamps
    ``label_updated_at``; when it overwrites a model-scored row it preserves the
    model's prediction into ``model_predicted`` (a free drift datapoint),
    otherwise the existing ``model_predicted`` is left as-is.
    """
    if score.source == matching_models.MatchScoreSource.MODEL:
        score.model_predicted = score.score
    score.score = overall
    score.subscores = result.assessment.subscores.model_dump(mode="json")
    score.rationale = result.assessment.rationale
    score.source = matching_models.MatchScoreSource.LLM
    score.prompt_key = result.prompt_key
    score.prompt_version = result.prompt_version
    score.model_version_id = None
    score.scored_at = now
    score.label_updated_at = now


def _apply_model_score(
    score: matching_models.MatchScore,
    prediction: MatchPrediction,
    model_version_id: uuid.UUID,
    now: datetime,
) -> None:
    """Write a model-path score: fit-feature subscores, no rationale/prompt.

    A model prediction is not a training label, so ``label_updated_at`` is left
    untouched; ``model_predicted`` is reset to NULL because the row now *is* the
    model's prediction.
    """
    score.score = prediction.score
    score.subscores = prediction.subscores
    score.rationale = None
    score.source = matching_models.MatchScoreSource.MODEL
    score.prompt_key = None
    score.prompt_version = None
    score.model_version_id = model_version_id
    score.model_predicted = None
    score.scored_at = now


def _ensure_score_row(
    s: Session,
    existing: matching_models.MatchScore | None,
    profile_id: uuid.UUID,
    cluster_id: uuid.UUID,
) -> matching_models.MatchScore:
    if existing is not None:
        return existing
    row = matching_models.MatchScore(profile_id=profile_id, cluster_id=cluster_id)
    s.add(row)
    return row


def _resolve_active_predictor(
    s: Session, profile_id: uuid.UUID, load_predictor: LoadPredictor
) -> tuple[matching_models.MatchModel, MatchPredictor] | None:
    """Return the profile's active model row and its loaded predictor.

    ``None`` (→ LLM path) when the profile has no active model or the
    predictor cannot be loaded — a registry/artifact-store outage degrades to
    LLM scoring instead of failing the outbox row.
    """
    model = s.scalars(
        select(matching_models.MatchModel).where(
            matching_models.MatchModel.profile_id == profile_id,
            matching_models.MatchModel.status == matching_models.MatchModelStatus.ACTIVE,
        )
    ).first()
    if model is None or not model.mlflow_model_uri:
        return None
    try:
        return model, load_predictor(model.id, model.mlflow_model_uri)
    except Exception as exc:  # noqa: BLE001
        log.warn(
            "match model load failed, falling back to LLM scoring",
            profile_id=str(profile_id),
            model_id=str(model.id),
            error_type=type(exc).__name__,
            exc=exc,
        )
        return None


def _process(
    s: Session,
    *,
    job: matching_models.MatchScoringJob,
    load_predictor: LoadPredictor,
) -> None:
    """Score the pair (or skip) and finalize the outbox row in one commit."""
    profile_id, cluster_id = job.profile_id, job.cluster_id
    try:
        profile = s.get(doc_models.UserProfile, profile_id)
        if profile is None or profile.deleted_at is not None:
            raise _TargetMissing(f"profile {profile_id} not found for scoring job")
        cluster = s.get(JobCluster, cluster_id)
        if cluster is None:
            raise _TargetMissing(f"cluster {cluster_id} not found for scoring job")
        filter_row = s.scalars(
            select(matching_models.ProfileMatchFilter).where(
                matching_models.ProfileMatchFilter.profile_id == profile_id
            )
        ).first()
        if filter_row is None:
            raise _TargetMissing(f"match filter for profile {profile_id} not found")

        if profile.status != doc_models.ProfileStatus.FINALIZED:
            _mark_skipped(job)
            s.commit()
            log.info(
                "match scoring skipped: profile not finalized",
                profile_id=str(profile_id), cluster_id=str(cluster_id),
                status=profile.status.value,
            )
            return

        existing = s.scalars(
            select(matching_models.MatchScore).where(
                matching_models.MatchScore.profile_id == profile_id,
                matching_models.MatchScore.cluster_id == cluster_id,
            )
        ).first()
        if existing is not None and existing.feedback is not None:
            _mark_skipped(job)
            s.commit()
            log.info(
                "match scoring skipped: user feedback preserved",
                profile_id=str(profile_id), cluster_id=str(cluster_id),
            )
            return

        # The score row is created only after a score exists: creating it
        # earlier would let the session autoflush a half-built row (NULL
        # score) during the intermediate SELECTs below.
        resolved = _resolve_active_predictor(s, profile_id, load_predictor)
        if resolved is not None:
            model_row, predictor = resolved
            prediction = predictor.predict(build_job_doc(cluster))
            existing = _ensure_score_row(s, existing, profile_id, cluster_id)
            _apply_model_score(existing, prediction, model_row.id, _utcnow())
        else:
            result, overall = _run_llm_scorer(s, profile_id, cluster)
            existing = _ensure_score_row(s, existing, profile_id, cluster_id)
            _apply_score(existing, result, overall, _utcnow())

        job.status = matching_models.MatchScoringJobStatus.COMPLETED
        job.completed_at = existing.scored_at
        s.commit()
        log.info(
            "match scored",
            profile_id=str(profile_id), cluster_id=str(cluster_id),
            score=str(existing.score), source=existing.source.value,
        )
    except _PERMANENT_ERRORS as exc:
        s.rollback()
        _mark_failed(job, exc)
        s.commit()
        log.error(
            "match scoring permanently failed (no retry)",
            profile_id=str(profile_id), cluster_id=str(cluster_id),
            error_type=type(exc).__name__, exc=exc,
        )
    except Exception as exc:  # noqa: BLE001
        s.rollback()
        _mark_failed(job, exc)
        s.commit()
        log.error(
            "match scoring failed",
            profile_id=str(profile_id), cluster_id=str(cluster_id), exc=exc,
        )
        raise


def score_match_callable(
    job_id: str,
    *,
    session_factory: Callable[[], Session] | None = None,
    load_predictor: LoadPredictor | None = None,
) -> None:
    session_factory = session_factory or get_session_factory()
    job_uid = uuid.UUID(job_id)

    with session_factory() as s:
        job = s.get(matching_models.MatchScoringJob, job_uid)
        if job is None:
            log.warn("match scoring job vanished before processing", job_id=job_id)
            return
        _begin_attempt(job)
        s.commit()
        _process(s, job=job, load_predictor=load_predictor or _load_predictor_cached)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.matching_tasks.score_match",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def score_match(job_id: str) -> None:
    score_match_callable(job_id)


def _enqueue_score(job_id: uuid.UUID) -> Any:
    return score_match.delay(str(job_id))


def _rescore(s: Session, score_id: uuid.UUID) -> None:
    """Re-judge one trickle-selected model score with the LLM (see the task doc).

    The prior model score is preserved into ``model_predicted`` (a free drift
    datapoint) and the row is rewritten as an LLM label — both handled by
    :func:`_apply_score`, which already captures a model row's prediction and
    stamps ``label_updated_at``. There is no outbox row: a lost rescore is
    re-picked by tomorrow's trickle, so permanent conditions return cleanly and
    only transient errors re-raise for Celery autoretry.
    """
    score = s.get(matching_models.MatchScore, score_id)
    if score is None:
        log.warn("trickle rescore skipped: score row vanished", score_id=str(score_id))
        return
    if score.feedback is not None:
        log.info(
            "trickle rescore skipped: feedback appeared",
            score_id=str(score_id), feedback=score.feedback.value,
        )
        return
    if score.source != matching_models.MatchScoreSource.MODEL:
        log.info(
            "trickle rescore skipped: row already re-labelled",
            score_id=str(score_id), source=score.source.value,
        )
        return

    profile_id, cluster_id = score.profile_id, score.cluster_id
    try:
        profile = s.get(doc_models.UserProfile, profile_id)
        if profile is None or profile.deleted_at is not None:
            log.warn(
                "trickle rescore skipped: profile vanished",
                score_id=str(score_id), profile_id=str(profile_id),
            )
            return
        if profile.status != doc_models.ProfileStatus.FINALIZED:
            log.info(
                "trickle rescore skipped: profile not finalized",
                score_id=str(score_id), profile_id=str(profile_id),
                status=profile.status.value,
            )
            return
        cluster = s.get(JobCluster, cluster_id)
        if cluster is None:
            log.warn(
                "trickle rescore skipped: cluster vanished",
                score_id=str(score_id), cluster_id=str(cluster_id),
            )
            return

        result, overall = _run_llm_scorer(s, profile_id, cluster)
        _apply_score(score, result, overall, _utcnow())
        s.commit()
        log.info(
            "trickle rescored",
            score_id=str(score_id), profile_id=str(profile_id),
            cluster_id=str(cluster_id), score=str(score.score),
        )
    except _PERMANENT_ERRORS as exc:
        s.rollback()
        log.error(
            "trickle rescore permanently failed (no retry)",
            score_id=str(score_id), profile_id=str(profile_id),
            cluster_id=str(cluster_id), error_type=type(exc).__name__, exc=exc,
        )
    except Exception as exc:  # noqa: BLE001
        s.rollback()
        log.error(
            "trickle rescore failed",
            score_id=str(score_id), profile_id=str(profile_id),
            cluster_id=str(cluster_id), exc=exc,
        )
        raise


def rescore_match_llm_callable(
    score_id: str,
    *,
    session_factory: Callable[[], Session] | None = None,
) -> None:
    """Re-label one model-scored ``match_scores`` row via the LLM (M30-T3)."""
    session_factory = session_factory or get_session_factory()
    with session_factory() as s:
        _rescore(s, uuid.UUID(score_id))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.matching_tasks.rescore_match_llm",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def rescore_match_llm(score_id: str) -> None:
    rescore_match_llm_callable(score_id)


def _enqueue_rescore(score_id: uuid.UUID) -> Any:
    return rescore_match_llm.delay(str(score_id))


def backfill_profile_matches_callable(
    profile_id: str,
    *,
    session_factory: Callable[[], Session] | None = None,
    enqueue_score: Callable[[uuid.UUID], Any] | None = None,
) -> list[uuid.UUID]:
    """Score the newest unscored clusters matching a finalized profile's filter.

    Delegates to :class:`MatchScoringDispatchService`; the Celery enqueue is
    injected (defaulting to ``score_match.delay``) so tests can drive it without
    a broker.
    """
    session_factory = session_factory or get_session_factory()
    enqueue = enqueue_score or _enqueue_score
    profile_uid = uuid.UUID(profile_id)
    with session_factory() as s:
        service = MatchScoringDispatchService(s, enqueue_score=enqueue)
        return service.backfill_profile(profile_uid)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.matching_tasks.backfill_profile_matches",
)
def backfill_profile_matches(profile_id: str) -> None:
    backfill_profile_matches_callable(profile_id)


def dispatch_match_scoring_callable(
    *,
    session_factory: Callable[[], Session] | None = None,
    enqueue_score: Callable[[uuid.UUID], Any] | None = None,
    enqueue_train: Callable[[uuid.UUID], Any] | None = None,
) -> list[uuid.UUID]:
    """Score newly enhanced clusters against every finalized profile's filter.

    The steady-state dispatch tick (M27-T6); delegates to
    :meth:`MatchScoringDispatchService.dispatch_new_clusters`. Each tick also
    runs the first-train trigger (M29-T4): profiles that have accumulated
    enough match scores but have no active model (and no candidate inside the
    guard window) get a ``train_match_model`` task enqueued. Both Celery
    enqueues are injected (defaulting to ``.delay``) so tests drive the tick
    without a broker.
    """
    session_factory = session_factory or get_session_factory()
    enqueue = enqueue_score or _enqueue_score
    enqueue_training = enqueue_train or _enqueue_train
    with session_factory() as s:
        service = MatchScoringDispatchService(s, enqueue_score=enqueue)
        job_ids = service.dispatch_new_clusters()

        due_profiles = MatchTrainingService(s).due_first_train_profile_ids()
        for profile_id in due_profiles:
            enqueue_training(profile_id)
        if due_profiles:
            log.info(
                "first-train trigger enqueued",
                profiles=len(due_profiles),
            )
        return job_ids


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.matching_tasks.dispatch_match_scoring",
)
def dispatch_match_scoring() -> None:
    dispatch_match_scoring_callable()


def matching_maintenance_callable(
    *,
    session_factory: Callable[[], Session] | None = None,
    enqueue_train: Callable[[uuid.UUID], Any] | None = None,
    enqueue_rescore: Callable[[uuid.UUID], Any] | None = None,
) -> list[uuid.UUID]:
    """Consolidated hourly maintenance tick (M30-T2/T3): drift retrains + trickle.

    Enqueues ``train_match_model`` for every profile whose fresh labels have
    drifted from its active model, then dispatches the daily LLM trickle
    (M30-T3): for each finalized active-model profile due within
    :data:`~app.services.matching.maintenance_service.TRICKLE_WINDOW`, its
    least-confident model scores are re-judged by ``rescore_match_llm``. The M29
    quality gate still decides retrain acceptance. Both Celery enqueues are
    injected (defaulting to ``.delay``) so tests drive the tick without a broker.

    ``last_run_at`` stamps for every due profile are committed *before* any
    rescore is published (persist-then-publish): a lost enqueue is re-picked by
    tomorrow's trickle. Returns the profile ids a retrain was enqueued for.
    """
    session_factory = session_factory or get_session_factory()
    enqueue_training = enqueue_train or _enqueue_train
    enqueue_relabel = enqueue_rescore or _enqueue_rescore
    with session_factory() as s:
        service = MatchMaintenanceService(s)
        drifted = service.drifted_profile_ids()
        for profile_id in drifted:
            enqueue_training(profile_id)

        due = service.trickle_due_score_ids()
        for profile_id in due:
            service.mark_trickle_ran(profile_id)
        s.commit()

        trickle_score_ids = [score_id for ids in due.values() for score_id in ids]
        for score_id in trickle_score_ids:
            enqueue_relabel(score_id)

        log.info(
            "matching maintenance tick",
            drift_retrains=len(drifted),
            trickle_rescores=len(trickle_score_ids),
        )
        return drifted


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.matching_tasks.matching_maintenance",
)
def matching_maintenance() -> None:
    matching_maintenance_callable()


def train_match_model_callable(
    profile_id: str,
    *,
    session_factory: Callable[[], Session] | None = None,
    service_factory: Callable[[Session], MatchTrainingService] | None = None,
) -> None:
    """Train, gate, and (maybe) activate one profile's match model (M29-T4).

    All failure handling lives in :class:`MatchTrainingService` — a handled
    failure marks the candidate row ``REJECTED`` and never re-raises, because
    retrying deterministically fails the same way and the first-train trigger /
    drift trigger (M30) re-enqueue training once conditions change. The service
    factory is injected so tests supply fake trainers and registries.
    """
    session_factory = session_factory or get_session_factory()
    make_service = service_factory or MatchTrainingService
    with session_factory() as s:
        make_service(s).train_profile(uuid.UUID(profile_id))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.matching_tasks.train_match_model",
)
def train_match_model(profile_id: str) -> None:
    train_match_model_callable(profile_id)


def _enqueue_train(profile_id: uuid.UUID) -> Any:
    return train_match_model.delay(str(profile_id))
