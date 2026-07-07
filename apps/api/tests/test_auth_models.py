"""Tests for authentication models (M25)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.auth import UserRole, UserSession
from app.models.documents import User


def _make_user(db: Session, role: UserRole = UserRole.USER) -> User:
    """Create a test user."""
    user = User(
        email=f"{uuid.uuid4().hex}@example.com",
        display_name="Test User",
        password_hash="$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        role=role,
    )
    db.add(user)
    db.commit()
    return user


def test_user_role_default(db: Session) -> None:
    """User role defaults to USER when not specified."""
    user = User(
        email="test@example.com",
        display_name="Test",
        password_hash="hash",
    )
    db.add(user)
    db.commit()
    assert user.role == UserRole.USER


def test_user_role_admin(db: Session) -> None:
    """User can be created with admin role."""
    user = User(
        email="admin@example.com",
        display_name="Admin",
        password_hash="hash",
        role=UserRole.ADMIN,
    )
    db.add(user)
    db.commit()
    assert user.role == UserRole.ADMIN


def test_user_session_creation(db: Session) -> None:
    """UserSession is created with correct timestamps."""
    user = _make_user(db)
    now = datetime.now(tz=timezone.utc)
    expires_at = now + timedelta(days=14)

    session = UserSession(
        user_id=user.id,
        token_hash="abc123def456789",
        expires_at=expires_at,
    )
    db.add(session)
    db.commit()

    assert session.id is not None
    assert session.user_id == user.id
    assert session.token_hash == "abc123def456789"
    assert session.created_at is not None
    # SQLite loses timezone info, so compare without timezone.
    assert session.expires_at.replace(tzinfo=None) == expires_at.replace(tzinfo=None)


def test_user_session_token_hash_unique(db: Session) -> None:
    """token_hash must be unique across sessions."""
    user1 = _make_user(db)
    user2 = _make_user(db)
    now = datetime.now(tz=timezone.utc)
    expires_at = now + timedelta(days=14)
    token_hash = "duplicate_hash_123"

    db.add(
        UserSession(
            user_id=user1.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
    )
    db.commit()

    db.add(
        UserSession(
            user_id=user2.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_user_session_fk_defined(db: Session) -> None:
    """UserSession has a foreign key to users with ON DELETE CASCADE.

    We verify the constraint is properly defined in the model by checking
    the schema (not testing cascade behavior, which is problematic with
    SQLite's FK implementation in tests).
    """
    from sqlalchemy import inspect

    # Get the foreign keys defined on the user_sessions table
    mapper = inspect(UserSession)
    fks = {fk.name for fk in mapper.mapped_table.foreign_keys}

    # Should have a FK to users table
    assert len(fks) > 0, "UserSession should have at least one foreign key"

    # Verify the FK references the users table
    for fk in mapper.mapped_table.foreign_keys:
        if fk.column.table.name == "users":
            # Found the FK to users; verify CASCADE is set
            assert fk.ondelete.lower() == "cascade", (
                f"user_sessions.user_id FK should have ON DELETE CASCADE, "
                f"but has {fk.ondelete}"
            )
            return

    raise AssertionError(
        "Could not find foreign key from user_sessions to users table"
    )


def test_user_password_hash_not_null(db: Session) -> None:
    """password_hash must be provided (NOT NULL constraint)."""
    user = User(
        email="test@example.com",
        display_name="Test",
    )
    db.add(user)
    with pytest.raises(Exception):  # IntegrityError or TypeError depending on context
        db.commit()
    db.rollback()


def test_user_session_multiple_per_user(db: Session) -> None:
    """A user can have multiple concurrent sessions."""
    user = _make_user(db)
    now = datetime.now(tz=timezone.utc)

    sessions = [
        UserSession(
            user_id=user.id,
            token_hash=f"hash_{i}",
            expires_at=now + timedelta(days=14),
        )
        for i in range(3)
    ]
    db.add_all(sessions)
    db.commit()

    retrieved = db.query(UserSession).filter_by(user_id=user.id).all()
    assert len(retrieved) == 3
