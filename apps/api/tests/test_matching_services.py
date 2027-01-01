from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.documents import ProfileStatus, User, UserProfile
from app.models.matching import ProfileMatchFilter
from app.schemas.clusters import ClusterFilters
from app.services.matching import (
    InvalidStoredFilterError,
    MatchFilterNotFoundError,
    MatchFilterService,
)
from opencareerbazaar_shared.enums import EmploymentType, Seniority

from _support import configure_sqlite_savepoints

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)


@pytest.fixture()
def user(db: Session) -> User:
    row = User(email="match@example.com", password_hash=TEST_PASSWORD_HASH)
    db.add(row)
    db.commit()
    return row


def _profile(
    db: Session, user: User, *, status: ProfileStatus = ProfileStatus.READY
) -> UserProfile:
    profile = UserProfile(user_id=user.id, name="Main", status=status)
    db.add(profile)
    db.commit()
    return profile


def _service(db: Session, user: User) -> MatchFilterService:
    return MatchFilterService(db, user_id=user.id)


def test_put_creates_row_and_get_returns_it(db: Session, user: User) -> None:
    profile = _profile(db, user)
    service = _service(db, user)

    filters = ClusterFilters(seniority=[Seniority.SENIOR])
    model, stored = service.put(profile.id, filters)
    assert model.profile_id == profile.id
    assert stored.seniority == [Seniority.SENIOR]

    _, got = service.get(profile.id)
    assert got.seniority == [Seniority.SENIOR]


def test_put_stores_exclude_none_document(db: Session, user: User) -> None:
    profile = _profile(db, user)
    service = _service(db, user)

    service.put(profile.id, ClusterFilters(seniority=[Seniority.MID]))
    row = db.query(ProfileMatchFilter).filter_by(profile_id=profile.id).one()
    assert row.filters == {"seniority": ["mid"]}


def test_second_put_replaces_without_duplicate_row(db: Session, user: User) -> None:
    profile = _profile(db, user)
    service = _service(db, user)

    service.put(profile.id, ClusterFilters(seniority=[Seniority.JUNIOR]))
    service.put(profile.id, ClusterFilters(employment_type=[EmploymentType.CONTRACT]))

    rows = db.query(ProfileMatchFilter).filter_by(profile_id=profile.id).all()
    assert len(rows) == 1
    _, got = service.get(profile.id)
    assert got.seniority is None
    assert got.employment_type == [EmploymentType.CONTRACT]


def test_get_missing_filter_raises_not_found(db: Session, user: User) -> None:
    profile = _profile(db, user)
    with pytest.raises(MatchFilterNotFoundError):
        _service(db, user).get(profile.id)


def test_delete_removes_row_then_get_raises(db: Session, user: User) -> None:
    profile = _profile(db, user)
    service = _service(db, user)
    service.put(profile.id, ClusterFilters(seniority=[Seniority.LEAD]))

    service.delete(profile.id)
    assert db.query(ProfileMatchFilter).filter_by(profile_id=profile.id).count() == 0
    with pytest.raises(MatchFilterNotFoundError):
        service.get(profile.id)


def test_delete_without_filter_is_noop(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _service(db, user).delete(profile.id)


def test_cross_user_access_raises_not_found(db: Session, user: User) -> None:
    profile = _profile(db, user)
    _service(db, user).put(profile.id, ClusterFilters(seniority=[Seniority.SENIOR]))

    other = User(email="intruder@example.com", password_hash=TEST_PASSWORD_HASH)
    db.add(other)
    db.commit()
    other_service = _service(db, other)

    with pytest.raises(MatchFilterNotFoundError):
        other_service.get(profile.id)
    with pytest.raises(MatchFilterNotFoundError):
        other_service.put(profile.id, ClusterFilters(seniority=[Seniority.MID]))
    with pytest.raises(MatchFilterNotFoundError):
        other_service.delete(profile.id)


def test_get_missing_profile_raises_not_found(db: Session, user: User) -> None:
    with pytest.raises(MatchFilterNotFoundError):
        _service(db, user).get(uuid.uuid4())


def test_stored_filter_that_no_longer_validates_raises(db: Session, user: User) -> None:
    profile = _profile(db, user)
    db.add(
        ProfileMatchFilter(
            profile_id=profile.id, filters={"seniority": ["no_such_level"]}
        )
    )
    db.commit()
    with pytest.raises(InvalidStoredFilterError):
        _service(db, user).get(profile.id)


def test_put_on_finalized_profile_enqueues_backfill(db: Session, user: User) -> None:
    profile = _profile(db, user, status=ProfileStatus.FINALIZED)
    enqueued: list[uuid.UUID] = []
    service = MatchFilterService(
        db, user_id=user.id, enqueue_backfill=enqueued.append
    )

    service.put(profile.id, ClusterFilters(seniority=[Seniority.SENIOR]))

    assert enqueued == [profile.id]


def test_put_on_non_finalized_profile_does_not_enqueue(db: Session, user: User) -> None:
    profile = _profile(db, user, status=ProfileStatus.READY)
    enqueued: list[uuid.UUID] = []
    service = MatchFilterService(
        db, user_id=user.id, enqueue_backfill=enqueued.append
    )

    service.put(profile.id, ClusterFilters(seniority=[Seniority.SENIOR]))

    assert enqueued == []


def test_deleting_profile_cascades_filter_row() -> None:
    """Verified on an FK-enabled sqlite engine (the default test engine does
    not enforce foreign keys, so cascade cannot be observed there)."""
    engine = configure_sqlite_savepoints(
        create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        ),
        enable_foreign_keys=True,
    )
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            owner = User(email="cascade@example.com", password_hash=TEST_PASSWORD_HASH)
            session.add(owner)
            session.flush()
            profile = UserProfile(
                user_id=owner.id, name="Main", status=ProfileStatus.READY
            )
            session.add(profile)
            session.flush()
            MatchFilterService(session, user_id=owner.id).put(
                profile.id, ClusterFilters(seniority=[Seniority.SENIOR])
            )

            session.delete(profile)
            session.commit()

            assert session.query(ProfileMatchFilter).count() == 0
    finally:
        Base.metadata.drop_all(engine)
