"""Shared ``ClusterSummary`` construction for cluster and match listings.

Both the cluster search API (:class:`ClusterQueryService`) and the match read
API (:class:`app.services.matching.query_service.MatchQueryService`) render the
same ``ClusterSummary`` shape — including the capped source-portal badges — so
the summary construction and the portal-loading join live here once rather than
being forked per service.
"""

from __future__ import annotations

import uuid
from typing import cast

from sqlalchemy.orm import Session

from app.models.canonical import Job
from app.models.cluster import JobCluster
from app.models.ingestion import IngestionPortal
from sqlalchemy import select

from app.schemas.clusters import (
    ClusterLocationSummary,
    ClusterSourcePortalSummary,
    ClusterSummary,
)

_MAX_SOURCE_PORTALS = 5


def load_source_portals(
    session: Session, cluster_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[ClusterSourcePortalSummary]]:
    """Return up to :data:`_MAX_SOURCE_PORTALS` distinct portals per cluster.

    One join over ``jobs × ingestion_portals`` for the whole page, bucketed by
    cluster id. Every id in *cluster_ids* is present in the result (empty list
    when the cluster has no resolvable portals).
    """
    portals_by_cluster: dict[uuid.UUID, list[ClusterSourcePortalSummary]] = {
        cid: [] for cid in cluster_ids
    }
    if not cluster_ids:
        return portals_by_cluster
    join_rows = session.execute(
        select(
            Job.cluster_id,
            IngestionPortal.portal_id,
            IngestionPortal.name,
            IngestionPortal.icon_filename,
        )
        .join(IngestionPortal, IngestionPortal.id == Job.portal_uid)
        .where(Job.cluster_id.in_(cluster_ids))
    ).all()
    for cluster_id, portal_id, portal_name, icon_filename in join_rows:
        bucket = portals_by_cluster[cast(uuid.UUID, cluster_id)]
        if len(bucket) < _MAX_SOURCE_PORTALS and not any(
            p.portal_id == portal_id for p in bucket
        ):
            bucket.append(
                ClusterSourcePortalSummary(
                    portal_id=portal_id,
                    portal_name=portal_name,
                    portal_icon_filename=icon_filename,
                )
            )
    return portals_by_cluster


def to_cluster_summary(
    cluster: JobCluster,
    source_portals: list[ClusterSourcePortalSummary],
) -> ClusterSummary:
    """Project a ``JobCluster`` row and its portals into a ``ClusterSummary``."""
    return ClusterSummary(
        id=cluster.id,
        title=cluster.title,
        member_count=cluster.member_count,
        posted_at=cluster.posted_at,
        employment_type=cluster.employment_type,
        seniority=cluster.seniority,
        remote_policy=cluster.remote_policy,
        salary_min=cluster.salary_min,
        salary_max=cluster.salary_max,
        salary_currency=cluster.salary_currency,
        salary_period=cluster.salary_period,
        locations=[
            ClusterLocationSummary(
                country_iso2=loc.country_iso2,
                city=loc.city,
                is_primary=loc.is_primary,
            )
            for loc in cluster.locations
        ],
        skills=list(cluster.skills) if cluster.skills else None,
        source_portals=source_portals,
    )
