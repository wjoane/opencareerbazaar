"""Centralised model registry.

Importing this package side-effect-registers every SQLAlchemy model
class with :data:`app.db.base.Base.metadata`. Alembic's ``env.py``
imports it so autogenerate sees the full schema.
"""

from app.models.ingestion import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    ScrapeJob,
    SourceListingRef,
)

__all__ = [
    "IngestionPortal",
    "IngestionRun",
    "NormalizerJob",
    "RawListingSnapshot",
    "ScrapeJob",
    "SourceListingRef",
]
