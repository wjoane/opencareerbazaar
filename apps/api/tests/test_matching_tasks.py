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
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
)
from jobfitengine_deduplication import MatchReason
from jobfitengine_llm_gateway import CompletionError, DeterministicFakeCompletionClient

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
        assert score.prompt_version == 1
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


def test_score_logs_under_matching_component(session, monkeypatch, log_records):
    import app.workers.matching_tasks as mt

    _fake_client(monkeypatch)
    _, _, job_id = _seed(session)

    mt.score_match_callable(str(job_id), session_factory=session)

    scored = [r for r in log_records if r.message == "match scored"]
    assert scored, "expected a 'match scored' log line"
    assert all(r.component == "matching" and r.domain == "general" for r in scored)
