"""Centralised model registry.

Importing this package side-effect-registers every SQLAlchemy model
class with :data:`app.db.base.Base.metadata`. Alembic's ``env.py``
imports it so autogenerate sees the full schema.
"""

from app.models.canonical import (
    Company,
    Job,
    JobLanguage,
    JobLocation,
    JobVersion,
)
from app.models.cluster import (
    DedupJob,
    JobCluster,
    JobClusterLanguage,
    JobClusterLocation,
)
from app.models.enhancement import (
    EnhancerJob,
    EnhancerJobStatus,
)
from app.models.ingestion import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    ScrapeJob,
    SourceListingRef,
)

__all__ = [
    "Company",
    "DedupJob",
    "EnhancerJob",
    "EnhancerJobStatus",
    "IngestionPortal",
    "IngestionRun",
    "Job",
    "JobCluster",
    "JobClusterLanguage",
    "JobClusterLocation",
    "JobLanguage",
    "JobLocation",
    "JobVersion",
    "NormalizerJob",
    "RawListingSnapshot",
    "ScrapeJob",
    "SourceListingRef",
]
