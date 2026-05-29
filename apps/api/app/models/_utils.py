"""Shared helpers used by both canonical.py and cluster.py model modules."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Enum as SAEnum


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _pg_enum_owned(py_enum_cls: type, name: str) -> SAEnum:
    """Declare a SQLAlchemy Enum whose DB type is owned by this module."""
    return SAEnum(
        py_enum_cls,
        name=name,
        create_type=True,
        values_callable=lambda e: [m.value for m in e],
        native_enum=True,
    )


def _pg_enum_ref(py_enum_cls: type, name: str) -> SAEnum:
    """Reference a SQLAlchemy Enum type owned by another module."""
    return SAEnum(
        py_enum_cls,
        name=name,
        create_type=False,
        values_callable=lambda e: [m.value for m in e],
        native_enum=True,
    )
