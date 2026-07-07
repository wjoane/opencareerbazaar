"""Shared non-fixture helpers for the API test suite.

Kept out of ``conftest.py`` so it imports as a plain module: ``conftest`` is
reserved for pytest fixtures and hooks, not utility functions.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app
from app.models._utils import _utcnow
from app.models.auth import UserRole, UserSession
from app.models.documents import User

TEST_PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)


def configure_sqlite_savepoints(engine: Engine, enable_foreign_keys: bool = False) -> Engine:
    """Make a pysqlite engine honour SAVEPOINT rollback like Postgres.

    pysqlite mishandles SAVEPOINT unless we take over transaction control:
    disable the driver's implicit ``BEGIN`` and emit ``BEGIN`` ourselves.
    Without this a released SAVEPOINT (``CompanyResolver._create``) is not
    undone by an outer ``session.rollback()``, unlike Postgres. Every SQLite
    test engine routes through here so the fixtures cannot drift.
    (SQLAlchemy pysqlite recipe.) Returns ``engine`` for call chaining.

    If ``enable_foreign_keys`` is True, PRAGMA foreign_keys is set to ON
    (needed for cascade delete testing). Note: may break existing tests
    that have FK reference issues.
    """

    @event.listens_for(engine, "connect")
    def _disable_implicit_begin(dbapi_connection, connection_record):
        dbapi_connection.isolation_level = None
        if enable_foreign_keys:
            dbapi_connection.execute("PRAGMA foreign_keys = ON")

    @event.listens_for(engine, "begin")
    def _emit_begin(conn):
        conn.exec_driver_sql("BEGIN")

    return engine


def create_user_with_session(
    db: Session,
    *,
    email: str = "test@example.com",
    display_name: str | None = "Test User",
    role: UserRole = UserRole.USER,
    password_hash: str = TEST_PASSWORD_HASH,
) -> tuple[User, str]:
    """Create a user and an active session row for it.

    Returns the (User, raw_token) pair; the raw token is what a test sets as
    the ``jfe_session`` cookie value.
    """
    user = User(
        email=email,
        display_name=display_name,
        password_hash=password_hash,
        role=role,
    )
    db.add(user)
    db.flush()

    raw_token = secrets.token_urlsafe(32)
    session_row = UserSession(
        user_id=user.id,
        token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
        expires_at=_utcnow() + timedelta(days=14),
    )
    db.add(session_row)
    db.commit()

    return user, raw_token


def create_authenticated_client(
    db: Session,
    *,
    email: str = "test@example.com",
    role: UserRole = UserRole.USER,
) -> TestClient:
    """Create a TestClient carrying a valid session cookie for a fresh user.

    Overrides ``get_session`` to route through the test's own session; caller
    is responsible for clearing ``app.dependency_overrides`` afterwards.
    """
    _, raw_token = create_user_with_session(db, email=email, role=role)

    app.dependency_overrides[get_session] = lambda: db
    client = TestClient(app)
    client.cookies.set("jfe_session", raw_token)
    return client
