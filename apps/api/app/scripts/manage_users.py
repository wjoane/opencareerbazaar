"""Terminal user management CLI for the M25 authentication system.

Commands for listing, promoting, demoting, and password-resetting users.
Designed to run inside the API container via Make targets.

Typical container invocations:

    python -m app.scripts.manage_users list
    python -m app.scripts.manage_users promote alice@example.com
    python -m app.scripts.manage_users demote alice@example.com
    python -m app.scripts.manage_users reset-password alice@example.com

Exit codes:

* ``0`` on success
* ``1`` on error (unknown email, database error)
"""

from __future__ import annotations

import argparse
import secrets
import sys
from typing import Sequence

from opencareerbazaar_shared.logging import correlation_context, get_logger
from sqlalchemy.orm import Session

from app.db import get_session_factory
from app.models.auth import UserRole, UserSession
from app.models.documents import User
from app.services.auth.passwords import PasswordHasher

log = get_logger("api", "general")


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="User management for the M25 authentication system"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list", help="List all users")
    subparsers.add_parser(
        "promote", help="Promote a user to admin"
    ).add_argument("email", help="User email address")
    subparsers.add_parser(
        "demote", help="Demote an admin to regular user"
    ).add_argument("email", help="User email address")
    subparsers.add_parser(
        "reset-password", help="Reset a user's password and print the temporary password"
    ).add_argument("email", help="User email address")

    return parser.parse_args(argv)


def _list_users(session: Session) -> None:
    """Print all users as a formatted table."""
    users = session.query(User).order_by(User.created_at).all()

    if not users:
        print("No users found.")
        return

    print(f"{'ID':<38} {'Email':<30} {'Role':<8} {'Created':<26}")
    print("-" * 102)

    for user in users:
        created_str = user.created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
        print(f"{str(user.id):<38} {user.email:<30} {user.role.value:<8} {created_str:<26}")


def _find_user_or_fail(session: Session, email: str, action: str) -> User | None:
    """Look up a user by case-insensitive email, reporting a standard error if missing.

    Args:
        session: Database session.
        email: Email address to look up (case-insensitive).
        action: Short label for the calling command, used only in logs.

    Returns:
        The User if found, otherwise None (error already printed/logged).
    """
    email_lower = email.lower()
    user = session.query(User).filter_by(email=email_lower).first()

    if not user:
        print(f"Error: User with email '{email_lower}' not found.", file=sys.stderr)
        log.warn("user lookup failed: not found", action=action)

    return user


def _promote_user(session: Session, email: str) -> int:
    """Promote a user to admin. Returns 0 on success, 1 on error."""
    user = _find_user_or_fail(session, email, action="promote")
    if not user:
        return 1

    if user.role == UserRole.ADMIN:
        print(f"User {user.email} is already an admin.", file=sys.stdout)
        return 0

    user.role = UserRole.ADMIN
    session.commit()
    print(f"User {user.email} promoted to admin.")
    log.info("user promoted to admin", user_id=str(user.id))
    return 0


def _demote_user(session: Session, email: str) -> int:
    """Demote an admin to regular user. Returns 0 on success, 1 on error."""
    user = _find_user_or_fail(session, email, action="demote")
    if not user:
        return 1

    if user.role == UserRole.USER:
        print(f"User {user.email} is already a regular user.", file=sys.stdout)
        return 0

    user.role = UserRole.USER
    session.commit()
    print(f"User {user.email} demoted to regular user.")
    log.info("user demoted to regular user", user_id=str(user.id))
    return 0


def _reset_password(session: Session, email: str) -> int:
    """Reset a user's password, end all their sessions and print the temporary password.

    Returns 0 on success, 1 on error.
    """
    user = _find_user_or_fail(session, email, action="reset-password")
    if not user:
        return 1

    # Generate a temporary password (12 chars, URL-safe).
    temp_password = secrets.token_urlsafe(9)  # ~12 chars
    hasher = PasswordHasher()
    user.password_hash = hasher.hash(temp_password)
    revoked = session.query(UserSession).filter_by(user_id=user.id).delete()
    session.commit()

    print(f"Temporary password for {user.email}: {temp_password}")
    print("(This password is displayed once; store it safely.)")
    print(f"Signed out of {revoked} existing session(s).")
    log.info("password reset", user_id=str(user.id), sessions_revoked=revoked)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Main entry point."""
    args = _parse_args(argv)

    session_factory = get_session_factory()

    with correlation_context():
        session = session_factory()
        try:
            if args.command == "list":
                _list_users(session)
                return 0
            if args.command == "promote":
                return _promote_user(session, args.email)
            if args.command == "demote":
                return _demote_user(session, args.email)
            if args.command == "reset-password":
                return _reset_password(session, args.email)

            print(f"Unknown command: {args.command}", file=sys.stderr)
            return 1
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            log.error("manage_users error", exc=exc)
            return 1
        finally:
            session.close()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
