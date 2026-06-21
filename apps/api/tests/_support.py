"""Shared non-fixture helpers for the API test suite.

Kept out of ``conftest.py`` so it imports as a plain module: ``conftest`` is
reserved for pytest fixtures and hooks, not utility functions.
"""
from __future__ import annotations

from sqlalchemy import event
from sqlalchemy.engine import Engine


def configure_sqlite_savepoints(engine: Engine) -> Engine:
    """Make a pysqlite engine honour SAVEPOINT rollback like Postgres.

    pysqlite mishandles SAVEPOINT unless we take over transaction control:
    disable the driver's implicit ``BEGIN`` and emit ``BEGIN`` ourselves.
    Without this a released SAVEPOINT (``CompanyResolver._create``) is not
    undone by an outer ``session.rollback()``, unlike Postgres. Every SQLite
    test engine routes through here so the fixtures cannot drift.
    (SQLAlchemy pysqlite recipe.) Returns ``engine`` for call chaining.
    """

    @event.listens_for(engine, "connect")
    def _disable_implicit_begin(dbapi_connection, connection_record):
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _emit_begin(conn):
        conn.exec_driver_sql("BEGIN")

    return engine
