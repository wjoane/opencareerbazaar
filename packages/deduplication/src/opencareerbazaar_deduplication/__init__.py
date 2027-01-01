"""Cross-portal deduplication of normalized job versions.

Public surface: enums, Pydantic contracts, the MergeStrategy protocol,
the default RecencyFillStrategy, the pure fuzzy-title helpers, and the
ATS/company-identity matching helpers.

SQLAlchemy-bound matchers and the DeduplicationService persistence
layer live in ``apps/api/app/services/deduplication/`` — they need DB
session access to find candidate jobs, which keeps this package
SQLAlchemy-free.
"""

from __future__ import annotations

from .ats_registry import ATS_REGISTRY, AtsHit, AtsSystem, match_ats
from .company_identity import company_domain, extract_domain, is_denylisted_domain
from .contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
    MergedCluster,
)
from .enums import DedupJobStatus, MatchReason
from .fuzzy_title import normalize_title, title_fuzzy_ratio
from .merge import MergeStrategy, RecencyFillStrategy

__all__ = [
    "ATS_REGISTRY",
    "AtsHit",
    "AtsSystem",
    "ClusterCanonicalView",
    "ClusterLanguageRow",
    "ClusterLocationRow",
    "ClusterMember",
    "DedupJobStatus",
    "MatchReason",
    "MergeStrategy",
    "MergedCluster",
    "RecencyFillStrategy",
    "company_domain",
    "extract_domain",
    "is_denylisted_domain",
    "match_ats",
    "normalize_title",
    "title_fuzzy_ratio",
]
