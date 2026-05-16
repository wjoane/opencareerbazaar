"""Declarative ``Base`` for all SQLAlchemy models.

Models live in ``app.models.*`` and are imported by ``app.models.__init__``
so that ``Base.metadata`` is fully populated by the time Alembic's
``env.py`` reads it.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Project-wide declarative base."""
