from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.documents import (
    ProfileSource,
    ProfileStatus,
    ProfileVersion,
    ProfileVersionSource,
    Resume,
    ResumeParseStatus,
    User,
    UserProfile,
)


def _make_user(db: Session) -> User:
    user = User(
        email=f"{uuid.uuid4().hex}@example.com",
        display_name="Test User",
        password_hash="$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
    )
    db.add(user)
    db.commit()
    return user


def test_resume_defaults(db: Session) -> None:
    user = _make_user(db)
    resume = Resume(
        user_id=user.id,
        original_filename="cv.pdf",
        content_type="application/pdf",
        file_size_bytes=1234,
        storage_key="resumes/x/y.pdf",
    )
    db.add(resume)
    db.commit()
    assert resume.parse_status == ResumeParseStatus.UPLOADED
    assert resume.parsed_text is None
    assert resume.deleted_at is None
    assert resume.created_at is not None


def test_profile_version_unique_per_profile(db: Session) -> None:
    user = _make_user(db)
    profile = UserProfile(user_id=user.id, name="Main")
    db.add(profile)
    db.commit()
    assert profile.status == ProfileStatus.EMPTY
    db.add(
        ProfileVersion(
            profile_id=profile.id,
            version=1,
            data={"summary": "a"},
            source=ProfileVersionSource.MANUAL_EDIT,
        )
    )
    db.commit()
    db.add(
        ProfileVersion(
            profile_id=profile.id,
            version=1,
            data={"summary": "b"},
            source=ProfileVersionSource.MANUAL_EDIT,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_profile_finalized_status_round_trips(db: Session) -> None:
    user = _make_user(db)
    finalized_at = datetime(2026, 7, 12, 10, 30, tzinfo=timezone.utc)
    profile = UserProfile(
        user_id=user.id,
        name="Finalized",
        status=ProfileStatus.FINALIZED,
        finalized_at=finalized_at,
    )
    db.add(profile)
    db.commit()
    db.expire_all()

    loaded = db.get(UserProfile, profile.id)
    assert loaded is not None
    assert loaded.status == ProfileStatus.FINALIZED
    # SQLite (the in-memory test backend) does not preserve tzinfo on round-trip,
    # so compare against the naive wall-clock value; PostgreSQL keeps it tz-aware.
    assert loaded.finalized_at == finalized_at.replace(tzinfo=None)


def test_profile_finalized_at_defaults_none(db: Session) -> None:
    user = _make_user(db)
    profile = UserProfile(user_id=user.id, name="Main")
    db.add(profile)
    db.commit()
    assert profile.finalized_at is None


def test_profile_source_links_resume(db: Session) -> None:
    user = _make_user(db)
    profile = UserProfile(user_id=user.id, name="Main")
    resume = Resume(
        user_id=user.id,
        original_filename="cv.pdf",
        content_type="application/pdf",
        file_size_bytes=1,
        storage_key="k",
    )
    db.add_all([profile, resume])
    db.commit()
    db.add(ProfileSource(profile_id=profile.id, resume_id=resume.id))
    db.commit()
    links = db.query(ProfileSource).filter_by(profile_id=profile.id).all()
    assert [link.resume_id for link in links] == [resume.id]


def test_user_email_unique(db: Session) -> None:
    password_hash = (
        "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    )
    db.add(User(email="dup@example.com", password_hash=password_hash))
    db.commit()
    db.add(User(email="dup@example.com", password_hash=password_hash))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
