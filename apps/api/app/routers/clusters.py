from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_session
from app.schemas.clusters import (
    ClusterDetailResponse,
    ClusterPortalsResponse,
    ClusterSearchRequest,
    ClusterSearchResponse,
)
from app.services.clusters.service import ClusterQueryService

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.post("/search", response_model=ClusterSearchResponse)
def search_clusters(
    body: ClusterSearchRequest,
    session: Session = Depends(get_session),
) -> ClusterSearchResponse:
    return ClusterQueryService(session).search(body)


@router.get("/portals", response_model=ClusterPortalsResponse)
def list_cluster_portals(
    session: Session = Depends(get_session),
) -> ClusterPortalsResponse:
    return ClusterQueryService(session).portals()


@router.get("/{cluster_id}", response_model=ClusterDetailResponse)
def get_cluster(
    cluster_id: uuid.UUID,
    session: Session = Depends(get_session),
) -> ClusterDetailResponse:
    result = ClusterQueryService(session).get(cluster_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Cluster not found")
    return result
