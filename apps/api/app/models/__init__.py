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
from app.models.documents import (
    DEFAULT_USER_ID,
    ProfileSource,
    ProfileStatus,
    ProfileVersion,
    ProfileVersionSource,
    Resume,
    ResumeParseStatus,
    User,
    UserProfile,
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
    "DEFAULT_USER_ID",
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
    "ProfileSource",
    "ProfileStatus",
    "ProfileVersion",
    "ProfileVersionSource",
    "RawListingSnapshot",
    "Resume",
    "ResumeParseStatus",
    "ScrapeJob",
    "SourceListingRef",
    "User",
    "UserProfile",
]
