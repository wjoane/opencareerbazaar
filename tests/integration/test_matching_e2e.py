"""End-to-end M27 matching pipeline test against a real Postgres instance.

Covers the continuous dispatch tick (M27-T6) driving the LLM scoring worker
(M27-T4) on a freshly migrated throwaway database:

seed enhanced clusters + finalized profile + stored filter
    -> ``dispatch_match_scoring`` tick inserts ``match_scoring_jobs`` outbox rows
    -> ``score_match`` (DeterministicFakeCompletionClient, no real LLM)
       writes ``match_scores`` with the computed weighted overall
    -> a second tick is a no-op (idempotent) and the ``match_dispatch_state``
       watermark has advanced to the max ``enhancer_jobs.completed_at`` seen.

Also locked in: a ``skipped``-enhancement cluster is dispatched (portals
configured without enhancement still get matched), a non-finalized profile is
excluded, and an already-scored pair is not re-enqueued.

Runs inside the dev compose ``api`` container via ``make test-integration``
(gated by the shared ``integration_env_or_skip`` fixture); skips cleanly
elsewhere. The throwaway database is migrated to head, so the
``match_dispatch_state`` singleton row (id = 1, NULL watermark) is present
exactly as in production.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.usefixtures("integration_env_or_skip")

_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)

# skills 0.9 * 0.30 + experience 0.8 * 0.20 + location_remote 0.7 * 0.15
# = 0.535 over renormalized weight 0.65 => 0.823 (matches test_matching_tasks).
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


@pytest.fixture(scope="module")
def session_factory(throwaway_db):
    engine = throwaway_db("_matching_e2e")
    return sessionmaker(bind=engine, future=True, autoflush=False, expire_on_commit=False)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _make_cluster(title: str):
    from app.models.cluster import JobCluster
    from jobfitengine_deduplication import MatchReason

    return JobCluster(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency-fill-v1",
        fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
        title=title,
        description_markdown="md",
        description_plain="Lead the backend team. Python and SQL required.",
        skills=["python", "sql"],
        member_count=1,
    )


def _make_profile(s, *, status, name: str):
    from app.models.documents import (
        ProfileVersion,
        ProfileVersionSource,
        User,
        UserProfile,
    )
    from app.models.matching import ProfileMatchFilter

    user = User(
        email=f"matching-e2e-{uuid.uuid4().hex}@example.com",
        password_hash=_PASSWORD_HASH,
    )
    s.add(user)
    s.flush()
    profile = UserProfile(user_id=user.id, name=name, status=status)
    s.add(profile)
    s.flush()
    s.add(
        ProfileVersion(
            profile_id=profile.id,
            version=1,
            data=_PROFILE_DATA,
            source=ProfileVersionSource.MANUAL_EDIT,
        )
    )
    s.add(ProfileMatchFilter(profile_id=profile.id, filters={}))
    return profile


def _seed_scenario(session_factory, base: datetime) -> dict[str, uuid.UUID]:
    """Seed the e2e fixture rows and return their ids by role.

    One finalized profile ("main") and one non-finalized profile ("draft"), both
    with an empty stored filter; three clusters whose enhancement finished at
    ``base``/``+5s``/``+10s`` — a ``completed`` one, a ``skipped`` one, and a
    ``completed`` one that the main profile has already scored.
    """
    from app.models.documents import ProfileStatus
    from app.models.enhancement import EnhancerJob, EnhancerJobStatus
    from app.models.matching import MatchScore, MatchScoreSource

    with session_factory() as s:
        profile = _make_profile(s, status=ProfileStatus.FINALIZED, name="Main")
        draft = _make_profile(s, status=ProfileStatus.READY, name="Draft")

        enhanced = _make_cluster("Enhanced backend role")
        skipped = _make_cluster("Skipped-enhancement backend role")
        already_scored = _make_cluster("Already scored backend role")
        s.add_all([enhanced, skipped, already_scored])
        s.flush()

        for cluster, status, offset in (
            (enhanced, EnhancerJobStatus.COMPLETED, 0),
            (skipped, EnhancerJobStatus.SKIPPED, 5),
            (already_scored, EnhancerJobStatus.COMPLETED, 10),
        ):
            s.add(
                EnhancerJob(
                    cluster_id=cluster.id,
                    status=status.value,
                    completed_at=base + timedelta(seconds=offset),
                )
            )
        s.add(
            MatchScore(
                profile_id=profile.id,
                cluster_id=already_scored.id,
                score=Decimal("0.500"),
                source=MatchScoreSource.LLM,
                scored_at=base,
            )
        )
        s.commit()
        return {
            "profile": profile.id,
            "draft": draft.id,
            "enhanced": enhanced.id,
            "skipped": skipped.id,
            "scored": already_scored.id,
        }


def test_dispatch_tick_to_scored_matches_round_trip(session_factory, monkeypatch):
    import app.workers.matching_tasks as mt
    from app.models.matching import (
        MatchDispatchState,
        MatchScore,
        MatchScoreSource,
        MatchScoringJob,
        MatchScoringJobStatus,
    )
    from jobfitengine_llm_gateway import DeterministicFakeCompletionClient

    monkeypatch.setattr(
        mt,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response=_ASSESSMENT),
    )

    base = _utcnow()
    ids = _seed_scenario(session_factory, base)
    max_completed = base + timedelta(seconds=10)

    # First tick: freshly enhanced (completed + skipped) clusters are dispatched
    # for the finalized profile only; the already-scored pair is excluded. The
    # enqueue is recorded instead of hitting the broker: the scoring hop below
    # invokes the task body synchronously, per the house e2e style.
    enqueued: list[uuid.UUID] = []
    job_ids = mt.dispatch_match_scoring_callable(
        session_factory=session_factory, enqueue_score=enqueued.append
    )
    assert enqueued == job_ids

    with session_factory() as s:
        outbox = s.scalars(select(MatchScoringJob)).all()
        assert {row.id for row in outbox} == set(job_ids)
        assert {(row.profile_id, row.cluster_id) for row in outbox} == {
            (ids["profile"], ids["enhanced"]),
            (ids["profile"], ids["skipped"]),
        }
        assert all(row.status == MatchScoringJobStatus.QUEUED for row in outbox)
        assert ids["draft"] not in {row.profile_id for row in outbox}
        assert ids["scored"] not in {row.cluster_id for row in outbox}

        assert s.get(MatchDispatchState, 1).enhancer_watermark == max_completed

    # Score the enqueued pairs through the real worker path (fake LLM client).
    for job_id in job_ids:
        mt.score_match_callable(str(job_id), session_factory=session_factory)

    with session_factory() as s:
        scores = s.scalars(
            select(MatchScore).where(MatchScore.cluster_id != ids["scored"])
        ).all()
        assert {(row.profile_id, row.cluster_id) for row in scores} == {
            (ids["profile"], ids["enhanced"]),
            (ids["profile"], ids["skipped"]),
        }
        for row in scores:
            assert row.score == _EXPECTED_SCORE
            assert row.source == MatchScoreSource.LLM
            assert row.subscores["skills"] == 0.9
            assert row.rationale == "Strong skills and experience overlap."
        outbox = s.scalars(select(MatchScoringJob)).all()
        assert all(row.status == MatchScoringJobStatus.COMPLETED for row in outbox)

    # Second tick: nothing new past the watermark — idempotent no-op.
    second = mt.dispatch_match_scoring_callable(
        session_factory=session_factory, enqueue_score=enqueued.append
    )

    assert second == []
    with session_factory() as s:
        assert len(s.scalars(select(MatchScoringJob)).all()) == 2
        assert s.get(MatchDispatchState, 1).enhancer_watermark == max_completed
