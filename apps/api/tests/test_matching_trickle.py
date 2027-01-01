"""LLM trickle selection + maintenance-tick dispatch (M30-T3).

Drives :meth:`MatchMaintenanceService.trickle_due_score_ids` /
``mark_trickle_ran`` and the trickle half of ``matching_maintenance_callable``
against an in-memory sqlite schema (no broker). The daily budget is lowered so a
handful of seeded model scores exercises the cap.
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
    MatchFeedback,
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
    MatchTrickleState,
)
from app.services.matching import MatchMaintenanceService
from opencareerbazaar_deduplication import MatchReason

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)

_BUDGET = 3


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    yield sessionmaker(eng)
    eng.dispose()


@pytest.fixture(autouse=True)
def _small_trickle_budget(monkeypatch):
    monkeypatch.setattr(settings, "matching_trickle_daily_budget", _BUDGET)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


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


def _add_active_model(s, profile_id: uuid.UUID) -> MatchModel:
    model = MatchModel(
        profile_id=profile_id,
        status=MatchModelStatus.ACTIVE,
        feature_extractor="tfidf_structured_v1",
        mlflow_run_id="run",
        mlflow_model_uri="runs:/run/model/pipeline.pkl",
        activated_at=_utcnow(),
    )
    s.add(model)
    s.flush()
    return model


def _add_score(
    s,
    profile_id: uuid.UUID,
    *,
    score: float,
    source: MatchScoreSource = MatchScoreSource.MODEL,
    feedback: MatchFeedback | None = None,
) -> uuid.UUID:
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
    row = MatchScore(
        profile_id=profile_id,
        cluster_id=cluster.id,
        score=Decimal(str(score)),
        source=source,
        feedback=feedback,
        feedback_at=_utcnow() if feedback is not None else None,
        scored_at=_utcnow(),
    )
    s.add(row)
    s.flush()
    return row.id


def test_selects_least_confident_first(session):
    with session() as s:
        profile = _new_profile(s)
        _add_active_model(s, profile.id)
        # abs(score - 0.5): 0.9 -> 0.4, 0.4 -> 0.1, 0.5 -> 0.0, 0.7 -> 0.2.
        ids = {
            val: _add_score(s, profile.id, score=val)
            for val in (0.9, 0.4, 0.5, 0.7)
        }
        s.commit()
        profile_id = profile.id
        # Least-confident first; the 0.9 row falls outside the budget of 3.
        expected = [ids[0.5], ids[0.4], ids[0.7]]

    with session() as s:
        due = MatchMaintenanceService(s).trickle_due_score_ids()
        assert due[profile_id] == expected


def test_budget_caps_selection(session):
    with session() as s:
        profile = _new_profile(s)
        _add_active_model(s, profile.id)
        for _ in range(_BUDGET + 2):
            _add_score(s, profile.id, score=0.5)
        s.commit()
        profile_id = profile.id

    with session() as s:
        due = MatchMaintenanceService(s).trickle_due_score_ids()
        assert len(due[profile_id]) == _BUDGET


def test_only_model_rows_without_feedback_selected(session):
    with session() as s:
        profile = _new_profile(s)
        _add_active_model(s, profile.id)
        model_id = _add_score(s, profile.id, score=0.5, source=MatchScoreSource.MODEL)
        _add_score(s, profile.id, score=0.5, source=MatchScoreSource.LLM)
        _add_score(
            s,
            profile.id,
            score=0.5,
            source=MatchScoreSource.MODEL,
            feedback=MatchFeedback.UP,
        )
        s.commit()
        profile_id = profile.id

    with session() as s:
        due = MatchMaintenanceService(s).trickle_due_score_ids()
        assert due[profile_id] == [model_id]


def test_non_finalized_and_inactive_profiles_excluded(session):
    with session() as s:
        finalized = _new_profile(s)
        _add_active_model(s, finalized.id)
        _add_score(s, finalized.id, score=0.5)

        ready = _new_profile(s, status=ProfileStatus.READY)
        _add_active_model(s, ready.id)
        _add_score(s, ready.id, score=0.5)

        no_model = _new_profile(s)
        _add_score(s, no_model.id, score=0.5)

        deleted = _new_profile(s)
        deleted.deleted_at = _utcnow()
        _add_active_model(s, deleted.id)
        _add_score(s, deleted.id, score=0.5)
        s.commit()
        finalized_id = finalized.id

    with session() as s:
        due = MatchMaintenanceService(s).trickle_due_score_ids()
        assert list(due.keys()) == [finalized_id]


def test_due_only_when_window_elapsed(session):
    with session() as s:
        fresh = _new_profile(s)
        _add_active_model(s, fresh.id)
        _add_score(s, fresh.id, score=0.5)
        s.add(
            MatchTrickleState(
                profile_id=fresh.id, last_run_at=_utcnow() - timedelta(hours=1)
            )
        )

        stale = _new_profile(s)
        _add_active_model(s, stale.id)
        _add_score(s, stale.id, score=0.5)
        s.add(
            MatchTrickleState(
                profile_id=stale.id, last_run_at=_utcnow() - timedelta(hours=25)
            )
        )
        s.commit()
        stale_id = stale.id

    with session() as s:
        due = MatchMaintenanceService(s).trickle_due_score_ids()
        assert list(due.keys()) == [stale_id]


def test_mark_trickle_ran_stamps_even_with_zero_eligible_rows(session):
    with session() as s:
        profile = _new_profile(s)
        _add_active_model(s, profile.id)
        # No model scores at all: the profile is still "due" and must be stamped
        # so it is not re-scanned every tick.
        s.commit()
        profile_id = profile.id

    with session() as s:
        service = MatchMaintenanceService(s)
        due = service.trickle_due_score_ids()
        assert due == {profile_id: []}
        service.mark_trickle_ran(profile_id)
        s.commit()

    with session() as s:
        state = s.get(MatchTrickleState, profile_id)
        assert state is not None and state.last_run_at is not None
        # No longer due on the next scan.
        assert MatchMaintenanceService(s).trickle_due_score_ids() == {}


def test_maintenance_tick_dispatches_trickle_and_stamps(session):
    import app.workers.matching_tasks as mt

    with session() as s:
        profile = _new_profile(s)
        _add_active_model(s, profile.id)
        score_id = _add_score(s, profile.id, score=0.5)
        s.commit()
        profile_id = profile.id

    rescored: list[uuid.UUID] = []
    result = mt.matching_maintenance_callable(
        session_factory=session,
        enqueue_train=lambda _pid: None,
        enqueue_rescore=rescored.append,
    )

    assert result == []
    assert rescored == [score_id]

    with session() as s:
        state = s.get(MatchTrickleState, profile_id)
        assert state is not None and state.last_run_at is not None
        # The stamp was committed, so a second tick dispatches nothing.
        rescored_again: list[uuid.UUID] = []
        mt.matching_maintenance_callable(
            session_factory=session,
            enqueue_train=lambda _pid: None,
            enqueue_rescore=rescored_again.append,
        )
        assert rescored_again == []
