"""Tests for AuthService: register, login, logout, session resolution (M25)."""

from __future__ import annotations

from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session

from app.models._utils import _utcnow
from app.models.auth import UserRole, UserSession
from app.models.documents import User
from app.services.auth.passwords import PasswordHasher
from app.services.auth.service import (
    AuthService,
    InvalidCredentials,
    RateLimited,
    UserAlreadyExists,
)

CLIENT_IP = "127.0.0.1"


class _AllowAllLimiter:
    """Fake LoginRateLimiter that never blocks; isolates AuthService from timing."""

    def allow(self, client_ip: str, email: str) -> bool:
        return True

    def reset(self, client_ip: str, email: str) -> None:
        pass


class _DenyLimiter:
    """Fake LoginRateLimiter that always blocks."""

    def allow(self, client_ip: str, email: str) -> bool:
        return False

    def reset(self, client_ip: str, email: str) -> None:
        pass


def _make_service(db: Session, limiter=None) -> AuthService:
    return AuthService(db, limiter or _AllowAllLimiter(), PasswordHasher())


def test_register_creates_user_and_valid_session(db: Session) -> None:
    """register() creates the user, an active session, and resolves the raw token."""
    service = _make_service(db)

    user, raw_token = service.register(
        email="New.User@Example.com",
        password="a-long-enough-password",
        client_ip=CLIENT_IP,
        display_name="New User",
    )

    assert user.email == "new.user@example.com"  # lowercased
    assert user.role == UserRole.USER
    assert user.password_hash != "a-long-enough-password"

    resolved = service.resolve_session(raw_token)
    assert resolved is not None
    assert resolved.id == user.id


def test_register_rejects_duplicate_email_case_insensitively(db: Session) -> None:
    """register() raises UserAlreadyExists regardless of email casing."""
    service = _make_service(db)
    service.register(
        email="dup@example.com", password="a-long-enough-password", client_ip=CLIENT_IP
    )

    with pytest.raises(UserAlreadyExists):
        service.register(
            email="DUP@example.com", password="another-long-password", client_ip=CLIENT_IP
        )


def test_register_raises_rate_limited(db: Session) -> None:
    """register() raises RateLimited without touching the database when blocked."""
    service = _make_service(db, limiter=_DenyLimiter())

    with pytest.raises(RateLimited):
        service.register(
            email="blocked@example.com", password="a-long-enough-password", client_ip=CLIENT_IP
        )

    assert db.query(User).count() == 0


def test_register_maps_unique_constraint_race_to_user_already_exists(db: Session) -> None:
    """A duplicate email that slips past the existence check still yields UserAlreadyExists.

    Simulates two concurrent registrations both passing the pre-commit
    existence check: the DB's unique constraint is the real backstop, and the
    service must translate that IntegrityError, not let it escape as a 500.
    """
    existing = User(email="racer@example.com", password_hash="x", role=UserRole.USER)
    db.add(existing)
    db.commit()

    service = _make_service(db)

    class _NoHitQuery:
        def filter_by(self, **kwargs):
            return self

        def first(self):
            return None

    with patch.object(db, "query", return_value=_NoHitQuery()):
        with pytest.raises(UserAlreadyExists):
            service.register(
                email="racer@example.com",
                password="a-long-enough-password",
                client_ip=CLIENT_IP,
            )


def test_login_succeeds_with_correct_password(db: Session) -> None:
    """login() returns the user and a session token that resolves back to them."""
    service = _make_service(db)
    user, _ = service.register(
        email="login@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    logged_in_user, raw_token = service.login(
        email="login@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    assert logged_in_user.id == user.id
    assert service.resolve_session(raw_token) is not None


def test_login_raises_invalid_credentials_for_wrong_password(db: Session) -> None:
    """login() raises the same error for a wrong password as for an unknown email."""
    service = _make_service(db)
    service.register(email="login2@example.com", password="correct-password-1", client_ip=CLIENT_IP)

    with pytest.raises(InvalidCredentials):
        service.login(email="login2@example.com", password="wrong-password", client_ip=CLIENT_IP)


def test_login_raises_invalid_credentials_for_unknown_email(db: Session) -> None:
    """login() raises InvalidCredentials (not a different error) for an unregistered email."""
    service = _make_service(db)

    with pytest.raises(InvalidCredentials):
        service.login(email="nobody@example.com", password="whatever-password", client_ip=CLIENT_IP)


def test_login_raises_rate_limited(db: Session) -> None:
    """login() raises RateLimited before touching credentials when blocked."""
    service = _make_service(db, limiter=_DenyLimiter())

    with pytest.raises(RateLimited):
        service.login(email="anyone@example.com", password="whatever-password", client_ip=CLIENT_IP)


def test_login_rehashes_password_when_hasher_requests_it(db: Session) -> None:
    """login() transparently rehashes the password when Argon2 parameters changed."""
    service = _make_service(db)
    user, _ = service.register(
        email="rehash@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )
    old_hash = user.password_hash

    class _AlwaysNeedsRehash(PasswordHasher):
        def needs_rehash(self, hash_str: str) -> bool:
            return True

    service.hasher = _AlwaysNeedsRehash()
    service.login(email="rehash@example.com", password="correct-password-1", client_ip=CLIENT_IP)

    assert user.password_hash != old_hash
    assert service.hasher.verify(user.password_hash, "correct-password-1")


def test_logout_deletes_the_session_row(db: Session) -> None:
    """logout() removes the session row so the token no longer resolves."""
    service = _make_service(db)
    _, raw_token = service.register(
        email="logout@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )
    assert service.resolve_session(raw_token) is not None

    service.logout(raw_token)

    assert service.resolve_session(raw_token) is None
    assert db.query(UserSession).count() == 0


def test_resolve_session_returns_none_for_unknown_token(db: Session) -> None:
    """resolve_session() returns None for a token with no matching session row."""
    service = _make_service(db)
    assert service.resolve_session("not-a-real-token") is None


def test_resolve_session_returns_none_and_deletes_expired_session(db: Session) -> None:
    """An expired session resolves to None and is cleaned up."""
    service = _make_service(db)
    user, raw_token = service.register(
        email="expired@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    session_row = db.query(UserSession).filter_by(user_id=user.id).one()
    session_row.expires_at = _utcnow() - timedelta(seconds=1)
    db.commit()

    assert service.resolve_session(raw_token) is None
    assert db.query(UserSession).filter_by(user_id=user.id).count() == 0


def test_resolve_session_handles_naive_expires_at(db: Session) -> None:
    """A naive expires_at (as SQLite round-trips it) is treated as UTC, not compared raw.

    Regression test: comparing a naive datetime against an aware "now" raises
    TypeError; resolve_session must coerce it first.
    """
    service = _make_service(db)
    user, raw_token = service.register(
        email="naive@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    session_row = db.query(UserSession).filter_by(user_id=user.id).one()
    session_row.expires_at = session_row.expires_at.replace(tzinfo=None)
    db.commit()

    resolved = service.resolve_session(raw_token)
    assert resolved is not None
    assert resolved.id == user.id


def test_resolve_session_returns_none_when_user_deleted(db: Session) -> None:
    """A session row whose user no longer exists resolves to None and is cleaned up."""
    service = _make_service(db)
    user, raw_token = service.register(
        email="ghost@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    db.query(UserSession).filter_by(user_id=user.id).delete()
    db.query(User).filter_by(id=user.id).delete()
    db.commit()

    # Re-create the session row pointing at the now-deleted user id (SQLite has
    # no FK enforcement by default), to isolate this branch from cascade delete.
    orphan = UserSession(
        user_id=user.id,
        token_hash=sha256(raw_token.encode()).hexdigest(),
        expires_at=_utcnow() + timedelta(days=1),
    )
    db.add(orphan)
    db.commit()

    assert service.resolve_session(raw_token) is None
    assert db.query(UserSession).count() == 0


def test_resolve_session_bumps_rolling_expiry_past_half_ttl(db: Session) -> None:
    """A session with less than half its TTL left gets its expiry pushed out."""
    service = _make_service(db)
    user, raw_token = service.register(
        email="rolling@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    session_row = db.query(UserSession).filter_by(user_id=user.id).one()
    session_row.expires_at = _utcnow() + timedelta(seconds=10)
    db.commit()
    original_expiry = session_row.expires_at

    service.resolve_session(raw_token)
    db.refresh(session_row)

    assert session_row.expires_at > original_expiry


def test_resolve_session_does_not_bump_expiry_within_first_half_of_ttl(db: Session) -> None:
    """A fresh session's expiry is left untouched (no unnecessary writes)."""
    service = _make_service(db)
    user, raw_token = service.register(
        email="fresh@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    session_row = db.query(UserSession).filter_by(user_id=user.id).one()
    original_expiry = session_row.expires_at

    service.resolve_session(raw_token)
    db.refresh(session_row)

    assert session_row.expires_at == original_expiry


def test_login_prunes_expired_sessions_for_the_user(db: Session) -> None:
    """A stale expired session for the user is pruned on the next successful login."""
    service = _make_service(db)
    user, _ = service.register(
        email="prune@example.com", password="correct-password-1", client_ip=CLIENT_IP
    )

    stale = UserSession(
        user_id=user.id,
        token_hash="stale-hash",
        expires_at=_utcnow() - timedelta(days=1),
    )
    db.add(stale)
    db.commit()
    assert db.query(UserSession).filter_by(user_id=user.id).count() == 2

    service.login(email="prune@example.com", password="correct-password-1", client_ip=CLIENT_IP)

    remaining = db.query(UserSession).filter_by(user_id=user.id).all()
    assert all(s.token_hash != "stale-hash" for s in remaining)
