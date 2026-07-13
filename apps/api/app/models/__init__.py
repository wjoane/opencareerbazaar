"""Centralised model registry.

Importing this package side-effect-registers every SQLAlchemy model
class with :data:`app.db.base.Base.metadata`. Alembic's ``env.py``
imports it so autogenerate sees the full schema.
"""

from app.models.auth import (
    UserRole,
    UserSession,
)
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
from app.models.matching import (
    MatchDispatchState,
    MatchFeedback,
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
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
    "MatchDispatchState",
    "MatchFeedback",
    "MatchScore",
    "MatchScoreSource",
    "MatchScoringJob",
    "MatchScoringJobStatus",
    "NormalizerJob",
    "ProfileMatchFilter",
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
    "UserRole",
    "UserSession",
]
