"""Admin matching-overview service + router tests (M30-T4).

Seeds a fixture that exercises every column of the per-profile health view:

* profile P1 (finalized) — a full loop: mixed-source labels, an open outbox in
  several states (plus terminal jobs that must be ignored), an active model with
  holdout metrics, a divergent-label batch that makes pending drift non-zero,
  and a stamped trickle run.
* profile P2 (finalized) — an empty profile: no scores, outbox, model, or
  trickle, so every metric reads zero/None.
* profile P3 (READY, not finalized) and P4 (finalized but soft-deleted) — both
  out of scope; the overview must never surface them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app
from app.models.auth import UserRole
from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, User, UserProfile
from app.models.matching import (
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    MatchTrickleState,
)
from app.services.matching import MatchAdminOverviewService
from opencareerbazaar_deduplication import MatchReason

from _support import TEST_PASSWORD_HASH, create_authenticated_client

_BASE = datetime(2026, 7, 1, tzinfo=timezone.utc)
_AFTER = _BASE + timedelta(days=1)
_TRICKLE_AT = datetime(2026, 7, 10, tzinfo=timezone.utc)


@dataclass
class Seed:
    p1: uuid.UUID
    p2: uuid.UUID


def _profile(
    db: Session, name: str, status: ProfileStatus, *, deleted: bool = False
) -> UserProfile:
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash=TEST_PASSWORD_HASH)
    db.add(user)
    db.flush()
    profile = UserProfile(
        user_id=user.id,
        name=name,
        status=status,
        deleted_at=_BASE if deleted else None,
    )
    db.add(profile)
    db.flush()
    return profile


def _cluster(db: Session) -> JobCluster:
    cluster = JobCluster(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency-fill-v1",
        fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
        title="Backend Engineer",
        description_markdown="md",
    )
    db.add(cluster)
    db.flush()
    return cluster


def _score(
    db: Session,
    profile_id: uuid.UUID,
    source: MatchScoreSource,
    *,
    score: float = 0.5,
    model_predicted: float | None = None,
    label_updated_at: datetime | None = None,
) -> None:
    db.add(
        MatchScore(
            profile_id=profile_id,
            cluster_id=_cluster(db).id,
            score=Decimal(str(score)),
            source=source,
            model_predicted=(None if model_predicted is None else Decimal(str(model_predicted))),
            label_updated_at=label_updated_at,
            scored_at=_BASE,
        )
    )


def _job(db: Session, profile_id: uuid.UUID, status: MatchScoringJobStatus) -> None:
    db.add(
        MatchScoringJob(
            profile_id=profile_id,
            cluster_id=_cluster(db).id,
            status=status,
        )
    )


@pytest.fixture()
def seed(db: Session) -> Seed:
    p1 = _profile(db, "Alpha", ProfileStatus.FINALIZED)
    p2 = _profile(db, "Zeta", ProfileStatus.FINALIZED)
    _profile(db, "Draft", ProfileStatus.READY)
    _profile(db, "Deleted", ProfileStatus.FINALIZED, deleted=True)

    # P1 divergent drift labels (source=llm) newer than the model's trained_at:
    # they count as both llm labels and pending drift.
    for _ in range(2):
        _score(
            db, p1.id, MatchScoreSource.LLM, score=1.0, model_predicted=0.0, label_updated_at=_AFTER
        )
    # P1 remaining labels by source (no model prediction → not drift).
    _score(db, p1.id, MatchScoreSource.LLM)
    _score(db, p1.id, MatchScoreSource.MODEL)
    _score(db, p1.id, MatchScoreSource.MODEL)
    _score(db, p1.id, MatchScoreSource.FEEDBACK)

    # P1 outbox: open states count; terminal states are ignored.
    _job(db, p1.id, MatchScoringJobStatus.QUEUED)
    _job(db, p1.id, MatchScoringJobStatus.QUEUED)
    _job(db, p1.id, MatchScoringJobStatus.IN_PROGRESS)
    _job(db, p1.id, MatchScoringJobStatus.FAILED)
    _job(db, p1.id, MatchScoringJobStatus.COMPLETED)
    _job(db, p1.id, MatchScoringJobStatus.SKIPPED)

    db.add(
        MatchModel(
            profile_id=p1.id,
            status=MatchModelStatus.ACTIVE,
            feature_extractor="tfidf_structured_v1",
            mlflow_run_id="run",
            mlflow_model_uri="runs:/run/model/pipeline.pkl",
            label_count=42,
            holdout_mae=Decimal("0.05"),
            holdout_r2=Decimal("0.8"),
            trained_at=_BASE,
            activated_at=_BASE,
            created_at=_BASE,
        )
    )
    db.add(
        MatchModel(
            profile_id=p1.id,
            status=MatchModelStatus.REJECTED,
            feature_extractor="tfidf_structured_v1",
            created_at=_AFTER,
            updated_at=_AFTER,
        )
    )
    db.add(MatchTrickleState(profile_id=p1.id, last_run_at=_TRICKLE_AT))
    db.commit()
    return Seed(p1=p1.id, p2=p2.id)


def _as_utc(value: datetime | None) -> datetime | None:
    """Normalize a stored timestamp for comparison.

    ``DateTime(timezone=True)`` round-trips tz-aware on PostgreSQL but tz-naive
    on the sqlite test schema; stamping UTC makes the assertion dialect-agnostic.
    """
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _row(response: dict, profile_id: uuid.UUID) -> dict:
    return next(r for r in response["profiles"] if r["profile_id"] == str(profile_id))


def test_overview_scopes_to_finalized_non_deleted_profiles(db: Session, seed: Seed) -> None:
    result = MatchAdminOverviewService(db).overview()
    assert [row.profile_name for row in result.profiles] == ["Alpha", "Zeta"]
    assert result.drift_min_labels == 25


def test_overview_aggregates_every_metric_for_a_full_profile(db: Session, seed: Seed) -> None:
    result = MatchAdminOverviewService(db).overview()
    row = next(r for r in result.profiles if r.profile_id == seed.p1)

    assert row.label_counts.llm == 3
    assert row.label_counts.model == 2
    assert row.label_counts.feedback == 1
    assert row.outbox_depth.queued == 2
    assert row.outbox_depth.in_progress == 1
    assert row.outbox_depth.failed == 1
    assert row.pending_drift_count == 2
    assert _as_utc(row.last_trickle_run_at) == _TRICKLE_AT

    assert row.last_training is not None
    assert row.last_training.status is MatchModelStatus.REJECTED
    assert _as_utc(row.last_training.at) == _AFTER
    assert row.last_training.holdout_r2 is None

    assert row.active_model is not None
    assert row.active_model.extractor == "tfidf_structured_v1"
    assert row.active_model.holdout_mae == Decimal("0.05")
    assert row.active_model.holdout_r2 == Decimal("0.8")
    assert _as_utc(row.active_model.trained_at) == _BASE
    assert row.active_model.label_count == 42


def test_overview_reads_zero_for_an_empty_profile(db: Session, seed: Seed) -> None:
    result = MatchAdminOverviewService(db).overview()
    row = next(r for r in result.profiles if r.profile_id == seed.p2)

    assert row.active_model is None
    assert row.last_training is None
    assert row.pending_drift_count == 0
    assert row.last_trickle_run_at is None
    assert row.label_counts.llm == 0
    assert row.label_counts.model == 0
    assert row.label_counts.feedback == 0
    assert row.outbox_depth.queued == 0
    assert row.outbox_depth.in_progress == 0
    assert row.outbox_depth.failed == 0


@pytest.fixture()
def admin_client(db: Session) -> TestClient:
    client = create_authenticated_client(db, email="admin@example.com", role=UserRole.ADMIN)
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def test_overview_endpoint_rejects_missing_session(db: Session) -> None:
    app.dependency_overrides[get_session] = lambda: db
    try:
        client = TestClient(app)
        assert client.get("/api/v1/admin/matching/overview").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_overview_endpoint_rejects_non_admin_user(db: Session) -> None:
    client = create_authenticated_client(db, email="user@example.com")
    try:
        assert client.get("/api/v1/admin/matching/overview").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_overview_endpoint_serves_seeded_aggregates(admin_client: TestClient, seed: Seed) -> None:
    response = admin_client.get("/api/v1/admin/matching/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["drift_min_labels"] == 25

    row = _row(body, seed.p1)
    assert row["label_counts"] == {"llm": 3, "model": 2, "feedback": 1}
    assert row["outbox_depth"] == {"queued": 2, "in_progress": 1, "failed": 1}
    assert row["pending_drift_count"] == 2
    assert row["active_model"]["label_count"] == 42
    assert _row(body, seed.p2)["active_model"] is None
