"""SQLAlchemy engine + session factory + FastAPI dependency.

Engine + ``SessionLocal`` are created lazily on first call. This keeps
importing :mod:`app.db` cheap and side-effect-free:

* unit tests can import models without the production database driver
  (``psycopg``) being installed;
* Alembic's offline mode can render SQL without ever opening a socket;
* ``--help`` and CLI introspection do not eagerly resolve dialect deps.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(
            settings.database_url,
            future=True,
            pool_pre_ping=True,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            future=True,
        )
    return _session_factory


class _SessionLocalProxy:
    """Backwards-compatible alias for ``SessionLocal()``.

    Calling ``SessionLocal()`` returns a fresh :class:`Session`. The
    proxy defers engine/sessionmaker construction so importing this
    module never opens a connection or imports the DB driver.
    """

    def __call__(self, *args: Any, **kwargs: Any) -> Session:
        return get_session_factory()(*args, **kwargs)


SessionLocal = _SessionLocalProxy()


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a transactional session.

    Commits on success, rolls back on exception, always closes the
    session. Use as ``session: Session = Depends(get_session)``.
    """

    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# Re-export ``engine`` as a module-level attribute that constructs on
# first access. Callers wanting the raw engine should prefer
# :func:`get_engine` for clarity; the attribute exists for
# ``from app.db import engine`` compatibility.
def __getattr__(name: str) -> Any:  # pragma: no cover - thin shim
    if name == "engine":
        return get_engine()
    raise AttributeError(name)
