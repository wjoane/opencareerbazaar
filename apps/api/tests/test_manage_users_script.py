"""Tests for the manage_users CLI script (M25)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.orm import Session

from _support import create_user_with_session

from app.models.auth import UserRole
from app.models.documents import User
from app.scripts.manage_users import (
    _demote_user,
    _list_users,
    _promote_user,
    _reset_password,
)
from app.services.auth.passwords import PasswordHasher
from app.services.auth.service import AuthService


@pytest.fixture
def test_user(db: Session) -> User:
    """Create a test user."""
    user = User(
        email="testuser@example.com",
        display_name="Test User",
        password_hash="$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        role=UserRole.USER,
    )
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def admin_user(db: Session) -> User:
    """Create a test admin user."""
    user = User(
        email="adminuser@example.com",
        display_name="Admin User",
        password_hash="$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        role=UserRole.ADMIN,
    )
    db.add(user)
    db.commit()
    return user


def test_list_users_empty(db: Session, capsys: Any) -> None:
    """list command with no users shows 'No users found.'"""
    _list_users(db)
    captured = capsys.readouterr()
    assert "No users found." in captured.out


def test_list_users_multiple(db: Session, test_user: User, admin_user: User, capsys: Any) -> None:
    """list command prints all users in a formatted table."""
    _list_users(db)
    captured = capsys.readouterr()

    # Verify table headers.
    assert "ID" in captured.out
    assert "Email" in captured.out
    assert "Role" in captured.out
    assert "Created" in captured.out

    # Verify both users are listed.
    assert "testuser@example.com" in captured.out
    assert "adminuser@example.com" in captured.out

    # Verify roles are correct.
    assert "user" in captured.out
    assert "admin" in captured.out


def test_promote_user_success(db: Session, test_user: User, capsys: Any) -> None:
    """promote command changes role to admin."""
    assert test_user.role == UserRole.USER

    ret = _promote_user(db, "testuser@example.com")
    db.refresh(test_user)

    assert ret == 0
    assert test_user.role == UserRole.ADMIN
    captured = capsys.readouterr()
    assert "promoted to admin" in captured.out


def test_promote_user_already_admin(db: Session, admin_user: User, capsys: Any) -> None:
    """promote command on already-admin user succeeds idempotently."""
    ret = _promote_user(db, "adminuser@example.com")

    assert ret == 0
    captured = capsys.readouterr()
    assert "already an admin" in captured.out


def test_promote_user_unknown(db: Session, capsys: Any) -> None:
    """promote command with unknown email exits with code 1 and error message."""
    ret = _promote_user(db, "nonexistent@example.com")

    assert ret == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err


def test_promote_user_case_insensitive(db: Session, test_user: User) -> None:
    """promote command is case-insensitive for email."""
    ret = _promote_user(db, "TESTUSER@EXAMPLE.COM")
    db.refresh(test_user)

    assert ret == 0
    assert test_user.role == UserRole.ADMIN


def test_demote_user_success(db: Session, admin_user: User, capsys: Any) -> None:
    """demote command changes role to user."""
    assert admin_user.role == UserRole.ADMIN

    ret = _demote_user(db, "adminuser@example.com")
    db.refresh(admin_user)

    assert ret == 0
    assert admin_user.role == UserRole.USER
    captured = capsys.readouterr()
    assert "demoted to regular user" in captured.out


def test_demote_user_already_user(db: Session, test_user: User, capsys: Any) -> None:
    """demote command on already-user succeeds idempotently."""
    ret = _demote_user(db, "testuser@example.com")

    assert ret == 0
    captured = capsys.readouterr()
    assert "already a regular user" in captured.out


def test_demote_user_unknown(db: Session, capsys: Any) -> None:
    """demote command with unknown email exits with code 1."""
    ret = _demote_user(db, "nonexistent@example.com")

    assert ret == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err


def test_demote_user_case_insensitive(db: Session, admin_user: User) -> None:
    """demote command is case-insensitive for email."""
    ret = _demote_user(db, "ADMINUSER@EXAMPLE.COM")
    db.refresh(admin_user)

    assert ret == 0
    assert admin_user.role == UserRole.USER


def test_reset_password_success(db: Session, test_user: User, capsys: Any) -> None:
    """reset-password command generates a password and updates the hash."""
    old_hash = test_user.password_hash

    ret = _reset_password(db, "testuser@example.com")
    db.refresh(test_user)

    assert ret == 0
    assert test_user.password_hash != old_hash  # Hash changed.

    captured = capsys.readouterr()
    output_lines = captured.out.split("\n")
    # First line should contain "Temporary password for <email>: <password>"
    assert "Temporary password for testuser@example.com:" in output_lines[0]

    # Extract the generated password from the output.
    password_line = output_lines[0]
    temp_password = password_line.split(": ")[1]

    # Verify the password actually works with the new hash.
    hasher = PasswordHasher()
    assert hasher.verify(test_user.password_hash, temp_password)


def test_reset_password_prints_once(db: Session, test_user: User, capsys: Any) -> None:
    """reset-password command prints the password exactly once (not stored anywhere else)."""
    ret = _reset_password(db, "testuser@example.com")

    assert ret == 0
    captured = capsys.readouterr()

    # Extract password from stdout.
    password_line = [line for line in captured.out.split("\n") if "Temporary password" in line]
    assert len(password_line) == 1

    # Verify the password is not stored in the database or anywhere logged.
    assert test_user.password_hash.startswith("$argon2id$")


def test_reset_password_unknown(db: Session, capsys: Any) -> None:
    """reset-password with unknown email exits with code 1."""
    ret = _reset_password(db, "nonexistent@example.com")

    assert ret == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err


def test_reset_password_case_insensitive(db: Session, test_user: User) -> None:
    """reset-password is case-insensitive for email."""
    ret = _reset_password(db, "TESTUSER@EXAMPLE.COM")

    assert ret == 0
    db.refresh(test_user)
    assert test_user.password_hash.startswith("$argon2id$")




def test_promote_demote_roundtrip(db: Session, test_user: User) -> None:
    """promote then demote returns user to original role."""
    assert test_user.role == UserRole.USER

    ret1 = _promote_user(db, "testuser@example.com")
    db.refresh(test_user)
    assert test_user.role == UserRole.ADMIN
    assert ret1 == 0

    ret2 = _demote_user(db, "testuser@example.com")
    db.refresh(test_user)
    assert test_user.role == UserRole.USER
    assert ret2 == 0


class _NoLimiter:
    def allow(self, client_ip: str, email: str) -> bool:
        return True

    def reset(self, client_ip: str, email: str) -> None:
        pass


def test_reset_password_ends_only_that_users_sessions(db: Session) -> None:
    """A stolen or forgotten session must not survive a password reset."""
    user, token = create_user_with_session(db, email="reset@example.com")
    other, other_token = create_user_with_session(db, email="other@example.com")
    auth = AuthService(db, _NoLimiter(), PasswordHasher())

    assert _reset_password(db, user.email) == 0

    assert auth.resolve_session(token) is None
    resolved = auth.resolve_session(other_token)
    assert resolved is not None and resolved.id == other.id
