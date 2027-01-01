# packages/deduplication/src/opencareerbazaar_deduplication/enums.py
"""Enum mirrors of the two Postgres types this component owns.

Mirrors the layout in ``packages/normalization/enums.py``: ``StrEnum``
subclasses so SQLAlchemy bound parameters serialise to plain strings
and Pydantic validates against the underlying values.

The Postgres types are created by Alembic migration
``0003_dedup_schema`` and read by the SQLAlchemy models in
``apps/api/app/models/cluster.py``.
"""

from __future__ import annotations

from enum import StrEnum


class MatchReason(StrEnum):
    """Which tier of the deterministic matcher produced a cluster membership."""

    URL = "url"
    FINGERPRINT_STRICT = "fingerprint_strict"
    FINGERPRINT_LOOSE = "fingerprint_loose"
    FUZZY_TITLE = "fuzzy_title"
    SINGLETON = "singleton"


class DedupJobStatus(StrEnum):
    """Lifecycle state of a ``dedup_jobs`` outbox row."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    FAILED = "failed"
