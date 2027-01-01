"""score_match: LLM match scoring worker + outbox lifecycle (M27-T4)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from _support import configure_sqlite_savepoints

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
    MatchFeedback,
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
)
from opencareerbazaar_deduplication import MatchReason
from opencareerbazaar_llm_gateway import CompletionError, DeterministicFakeCompletionClient
from opencareerbazaar_matching import MatchPrediction

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)

# skills 0.9 * 0.30 + experience 0.8 * 0.20 + location_remote 0.7 * 0.15
# = 0.535, over renormalized weight 0.65 => 0.8230769... => 0.823.
_ASSESSMENT = json.dumps(
    {
        "subscores": {
            "skills": 0.9,
            "experience": 0.8,
            "languages": None,
            "location_remote": 0.7,
            "education": None,
            "salary_fit": None,
        },
        "rationale": "Strong skills and experience overlap.",
    }
)
_EXPECTED_SCORE = Decimal("0.823")

_PROFILE_DATA = {
    "contact": {"name": "Ada Lovelace", "email": "ada@example.com", "location": "Berlin"},
    "summary": "Backend engineer.",
    "skills": ["python", "sql"],
}


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    yield Local
    eng.dispose()


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _seed(
    session_factory,
    *,
    status: ProfileStatus = ProfileStatus.FINALIZED,
    with_filter: bool = True,
    with_version: bool = True,
    with_job: bool = True,
    cluster_id_override: uuid.UUID | None = None,
    existing_feedback: MatchFeedback | None = None,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID | None]:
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
        cluster = JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="recency-fill-v1",
            fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
            title="Senior Backend Engineer",
            description_markdown="md",
            description_plain="Lead the backend team. Python and SQL required.",
            skills=["python", "sql"],
        )
        s.add(cluster)
        s.flush()
        if with_filter:
            s.add(ProfileMatchFilter(profile_id=profile.id, filters={}))
        if existing_feedback is not None:
            now = _utcnow()
            s.add(
                MatchScore(
                    profile_id=profile.id,
                    cluster_id=cluster.id,
                    score=Decimal("0.000"),
                    subscores={"skills": 0.5},
                    rationale="original",
                    source=MatchScoreSource.FEEDBACK,
                    feedback=existing_feedback,
                    feedback_at=now,
                    scored_at=now,
                )
            )
        job_id: uuid.UUID | None = None
        if with_job:
            job = MatchScoringJob(
                profile_id=profile.id,
                cluster_id=cluster_id_override or cluster.id,
            )
            s.add(job)
            s.flush()
            job_id = job.id
        s.commit()
        return profile.id, cluster.id, job_id


def _fake_client(monkeypatch, *, response: str = _ASSESSMENT) -> None:
    import app.workers.matching_tasks as mt

    monkeypatch.setattr(
        mt,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response=response),
    )


def test_success_writes_score_and_completes_outbox(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    profile_id, cluster_id, job_id = _seed(session)

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.profile_id == profile_id and score.cluster_id == cluster_id
        assert score.score == _EXPECTED_SCORE
        assert score.source == MatchScoreSource.LLM
        assert score.subscores["skills"] == 0.9
        assert score.subscores["languages"] is None
        assert score.rationale == "Strong skills and experience overlap."
        assert score.prompt_key == "matching/score_fit"
        assert score.prompt_version == 2
        assert score.scored_at is not None
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.COMPLETED
        assert job.completed_at is not None
        assert job.attempts == 1


def test_feedback_row_is_skipped_and_untouched(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    _, _, job_id = _seed(session, existing_feedback=MatchFeedback.DOWN)

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.score == Decimal("0.000")
        assert score.source == MatchScoreSource.FEEDBACK
        assert score.feedback == MatchFeedback.DOWN
        assert score.subscores == {"skills": 0.5}
        assert score.rationale == "original"
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.SKIPPED


def test_non_finalized_profile_is_skipped(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    _, _, job_id = _seed(session, status=ProfileStatus.READY)

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        assert s.scalars(select(MatchScore)).first() is None
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.SKIPPED


def test_deleted_profile_is_skipped(session, monkeypatch):
    """A failed row would be sent again by the outbox drainer."""
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)
    profile_id, _, job_id = _seed(session)
    with session() as s:
        s.get(UserProfile, profile_id).deleted_at = _utcnow()
        s.commit()

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        assert s.scalars(select(MatchScore)).first() is None
        assert s.get(MatchScoringJob, job_id).status == MatchScoringJobStatus.SKIPPED


def test_parse_error_marks_failed_without_retry(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch, response="not json at all")
    _, _, job_id = _seed(session)

    # A permanent parse failure returns normally (no Celery autoretry).
    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        assert s.scalars(select(MatchScore)).first() is None
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.FAILED
        assert job.last_error


def test_transient_error_marks_failed_and_reraises(session, monkeypatch):
    import app.workers.matching_tasks as mt

    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("upstream down", provider_status=503)

    monkeypatch.setattr(mt, "_build_completion_client", lambda: _Boom())
    _, _, job_id = _seed(session)

    with pytest.raises(CompletionError):
        mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        assert s.scalars(select(MatchScore)).first() is None
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.FAILED


def test_vanished_cluster_marks_failed_without_crash(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    _, _, job_id = _seed(session, cluster_id_override=uuid.uuid4())

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.FAILED
        assert job.last_error


def test_vanished_job_returns_cleanly(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)

    # No exception, nothing to mark: the outbox row is already gone.
    mt.score_match_callable(str(uuid.uuid4()), session_factory=session)


def _add_active_model(session_factory, profile_id: uuid.UUID) -> uuid.UUID:
    with session_factory() as s:
        model = MatchModel(
            profile_id=profile_id,
            status=MatchModelStatus.ACTIVE,
            feature_extractor="tfidf_structured_v1",
            mlflow_run_id="active-run",
            mlflow_model_uri="runs:/active-run/model/pipeline.pkl",
            activated_at=_utcnow(),
        )
        s.add(model)
        s.commit()
        return model.id


_FIT_FEATURES = {
    "skills": 1.0,
    "experience": 0.5,
    "languages": 0.5,
    "location_remote": 0.5,
    "education": 0.5,
    "salary_fit": 0.5,
}


class _FakePredictor:
    def __init__(self) -> None:
        self.calls = 0

    def predict(self, job) -> MatchPrediction:
        self.calls += 1
        return MatchPrediction(score=Decimal("0.750"), subscores=dict(_FIT_FEATURES))


def _no_llm(monkeypatch) -> None:
    import app.workers.matching_tasks as mt

    def _forbidden():
        raise AssertionError("LLM client must not be built on the model path")

    monkeypatch.setattr(mt, "_build_completion_client", _forbidden)


def test_active_model_takes_over_scoring(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)
    profile_id, cluster_id, job_id = _seed(session)
    model_id = _add_active_model(session, profile_id)
    predictor = _FakePredictor()

    mt.score_match_callable(
        str(job_id),
        session_factory=session,
        load_predictor=lambda mid, uri: predictor,
    )

    assert predictor.calls == 1
    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.profile_id == profile_id and score.cluster_id == cluster_id
        assert score.score == Decimal("0.750")
        assert score.source == MatchScoreSource.MODEL
        assert score.model_version_id == model_id
        assert score.subscores == _FIT_FEATURES
        assert score.rationale is None
        assert score.prompt_key is None and score.prompt_version is None
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.COMPLETED


def test_model_load_failure_falls_back_to_llm(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    profile_id, _, job_id = _seed(session)
    _add_active_model(session, profile_id)

    def _registry_down(mid, uri):
        raise ConnectionError("mlflow unreachable")

    mt.score_match_callable(
        str(job_id), session_factory=session, load_predictor=_registry_down
    )

    with session() as s:
        # Registry outage != scoring failure: the LLM path completed the row.
        score = s.scalars(select(MatchScore)).one()
        assert score.source == MatchScoreSource.LLM
        assert score.score == _EXPECTED_SCORE
        assert score.model_version_id is None
        job = s.get(MatchScoringJob, job_id)
        assert job.status == MatchScoringJobStatus.COMPLETED


def test_model_load_failure_logs_warn(session, monkeypatch, log_records):
    """The registry-outage fallback emits a ``warn`` (MLflow outage != failure)."""
    import app.workers.matching_tasks as mt
    from opencareerbazaar_shared.logging import LogLevel

    _fake_client(monkeypatch)
    profile_id, _, job_id = _seed(session)
    _add_active_model(session, profile_id)

    def _registry_down(mid, uri):
        raise ConnectionError("mlflow unreachable")

    mt.score_match_callable(
        str(job_id), session_factory=session, load_predictor=_registry_down
    )

    warns = [
        r
        for r in log_records
        if r.message == "match model load failed, falling back to LLM scoring"
    ]
    assert warns, "expected a model-load-failure warning"
    assert all(r.level == LogLevel.WARN for r in warns)
    assert all(r.component == "matching" for r in warns)


def test_feedback_row_skipped_even_with_active_model(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)
    profile_id, _, job_id = _seed(session, existing_feedback=MatchFeedback.UP)
    _add_active_model(session, profile_id)
    predictor = _FakePredictor()

    mt.score_match_callable(
        str(job_id),
        session_factory=session,
        load_predictor=lambda mid, uri: predictor,
    )

    assert predictor.calls == 0
    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.source == MatchScoreSource.FEEDBACK
        assert s.get(MatchScoringJob, job_id).status == MatchScoringJobStatus.SKIPPED


def test_llm_rescore_clears_model_provenance(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    profile_id, cluster_id, job_id = _seed(session)
    model_id = _add_active_model(session, profile_id)
    with session() as s:
        # A prior model-path score for the pair; the model row then retires.
        s.add(
            MatchScore(
                profile_id=profile_id,
                cluster_id=cluster_id,
                score=Decimal("0.400"),
                subscores=dict(_FIT_FEATURES),
                source=MatchScoreSource.MODEL,
                model_version_id=model_id,
                scored_at=_utcnow(),
            )
        )
        s.get(MatchModel, model_id).status = MatchModelStatus.RETIRED
        s.commit()

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.source == MatchScoreSource.LLM
        assert score.model_version_id is None
        assert score.score == _EXPECTED_SCORE


def test_llm_rescore_preserves_model_prediction_as_drift_datapoint(
    session, monkeypatch
):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    profile_id, cluster_id, job_id = _seed(session)
    model_id = _add_active_model(session, profile_id)
    with session() as s:
        s.add(
            MatchScore(
                profile_id=profile_id,
                cluster_id=cluster_id,
                score=Decimal("0.400"),
                subscores=dict(_FIT_FEATURES),
                source=MatchScoreSource.MODEL,
                model_version_id=model_id,
                scored_at=_utcnow(),
            )
        )
        s.get(MatchModel, model_id).status = MatchModelStatus.RETIRED
        s.commit()

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.source == MatchScoreSource.LLM
        assert score.model_predicted == Decimal("0.400")
        assert score.label_updated_at is not None


def test_model_path_clears_model_predicted_and_leaves_label_untouched(
    session, monkeypatch
):
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)
    profile_id, cluster_id, job_id = _seed(session)
    model_id = _add_active_model(session, profile_id)
    with session() as s:
        # A prior LLM label carrying drift bookkeeping; the model then overwrites.
        s.add(
            MatchScore(
                profile_id=profile_id,
                cluster_id=cluster_id,
                score=Decimal("0.500"),
                subscores={"skills": 0.5},
                source=MatchScoreSource.LLM,
                model_predicted=Decimal("0.300"),
                label_updated_at=_utcnow(),
                scored_at=_utcnow(),
            )
        )
        s.commit()

    mt.score_match_callable(
        str(job_id),
        session_factory=session,
        load_predictor=lambda mid, uri: _FakePredictor(),
    )

    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.source == MatchScoreSource.MODEL
        assert score.model_version_id == model_id
        assert score.model_predicted is None


def test_model_path_on_fresh_row_sets_no_label(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)
    profile_id, _, job_id = _seed(session)
    _add_active_model(session, profile_id)

    mt.score_match_callable(
        str(job_id),
        session_factory=session,
        load_predictor=lambda mid, uri: _FakePredictor(),
    )

    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.source == MatchScoreSource.MODEL
        assert score.label_updated_at is None
        assert score.model_predicted is None


def test_llm_score_on_fresh_row_stamps_label_without_prediction(
    session, monkeypatch
):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    _, _, job_id = _seed(session)

    mt.score_match_callable(str(job_id), session_factory=session)

    with session() as s:
        score = s.scalars(select(MatchScore)).one()
        assert score.source == MatchScoreSource.LLM
        assert score.label_updated_at is not None
        assert score.model_predicted is None


def _add_model_score(
    session_factory,
    profile_id: uuid.UUID,
    cluster_id: uuid.UUID,
    *,
    score: Decimal,
    source: MatchScoreSource = MatchScoreSource.MODEL,
    model_id: uuid.UUID | None = None,
    feedback: MatchFeedback | None = None,
) -> uuid.UUID:
    with session_factory() as s:
        now = _utcnow()
        row = MatchScore(
            profile_id=profile_id,
            cluster_id=cluster_id,
            score=score,
            subscores=dict(_FIT_FEATURES),
            source=source,
            model_version_id=model_id if source == MatchScoreSource.MODEL else None,
            feedback=feedback,
            feedback_at=now if feedback is not None else None,
            scored_at=now,
        )
        s.add(row)
        s.commit()
        return row.id


def test_rescore_relabels_model_score_preserving_prediction(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    profile_id, cluster_id, _ = _seed(session, with_job=False)
    model_id = _add_active_model(session, profile_id)
    score_id = _add_model_score(
        session, profile_id, cluster_id, score=Decimal("0.400"), model_id=model_id
    )

    mt.rescore_match_llm_callable(str(score_id), session_factory=session)

    with session() as s:
        score = s.get(MatchScore, score_id)
        assert score.source == MatchScoreSource.LLM
        assert score.score == _EXPECTED_SCORE
        assert score.model_predicted == Decimal("0.400")
        assert score.model_version_id is None
        assert score.subscores["skills"] == 0.9
        assert score.rationale == "Strong skills and experience overlap."
        assert score.prompt_key == "matching/score_fit"
        assert score.label_updated_at is not None


def test_rescore_skips_when_feedback_present(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)
    profile_id, cluster_id, _ = _seed(session, with_job=False)
    score_id = _add_model_score(
        session,
        profile_id,
        cluster_id,
        score=Decimal("0.000"),
        source=MatchScoreSource.FEEDBACK,
        feedback=MatchFeedback.DOWN,
    )

    mt.rescore_match_llm_callable(str(score_id), session_factory=session)

    with session() as s:
        score = s.get(MatchScore, score_id)
        assert score.source == MatchScoreSource.FEEDBACK
        assert score.feedback == MatchFeedback.DOWN
        assert score.score == Decimal("0.000")


def test_rescore_skips_non_model_source(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)
    profile_id, cluster_id, _ = _seed(session, with_job=False)
    score_id = _add_model_score(
        session,
        profile_id,
        cluster_id,
        score=Decimal("0.510"),
        source=MatchScoreSource.LLM,
    )

    mt.rescore_match_llm_callable(str(score_id), session_factory=session)

    with session() as s:
        score = s.get(MatchScore, score_id)
        assert score.source == MatchScoreSource.LLM
        assert score.score == Decimal("0.510")


def test_rescore_vanished_row_returns_cleanly(session, monkeypatch):
    import app.workers.matching_tasks as mt

    _no_llm(monkeypatch)

    mt.rescore_match_llm_callable(str(uuid.uuid4()), session_factory=session)


def test_rescore_transient_error_reraises(session, monkeypatch):
    import app.workers.matching_tasks as mt

    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("upstream down", provider_status=503)

    monkeypatch.setattr(mt, "_build_completion_client", lambda: _Boom())
    profile_id, cluster_id, _ = _seed(session, with_job=False)
    model_id = _add_active_model(session, profile_id)
    score_id = _add_model_score(
        session, profile_id, cluster_id, score=Decimal("0.480"), model_id=model_id
    )

    with pytest.raises(CompletionError):
        mt.rescore_match_llm_callable(str(score_id), session_factory=session)

    with session() as s:
        score = s.get(MatchScore, score_id)
        assert score.source == MatchScoreSource.MODEL
        assert score.score == Decimal("0.480")


def test_score_logs_under_matching_component(session, monkeypatch, log_records):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    _, _, job_id = _seed(session)

    mt.score_match_callable(str(job_id), session_factory=session)

    scored = [r for r in log_records if r.message == "match scored"]
    assert scored, "expected a 'match scored' log line"
    assert all(r.component == "matching" and r.domain == "general" for r in scored)
