from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.auth import require_admin
from app.db.session import get_session
from app.schemas.admin import (
    MatchOverviewResponse,
    PipelineSummaryResponse,
    PortalsResponse,
    RunPagesResponse,
    RunsResponse,
)
from app.services.admin.pipeline_stats import PipelineStatsService
from app.services.matching import MatchAdminOverviewService

router = APIRouter(dependencies=[Depends(require_admin)])


def get_stats_service(session: Session = Depends(get_session)) -> PipelineStatsService:
    return PipelineStatsService(session)


def get_match_overview_service(
    session: Session = Depends(get_session),
) -> MatchAdminOverviewService:
    return MatchAdminOverviewService(session)


@router.get("/pipeline/summary", response_model=PipelineSummaryResponse)
def pipeline_summary(
    portal_uid: uuid.UUID | None = None,
    run_uid: uuid.UUID | None = None,
    service: PipelineStatsService = Depends(get_stats_service),
) -> PipelineSummaryResponse:
    return service.stage_summaries(portal_uid=portal_uid, run_uid=run_uid)


@router.get("/portals", response_model=PortalsResponse)
def list_portals(
    service: PipelineStatsService = Depends(get_stats_service),
) -> PortalsResponse:
    return PortalsResponse(portals=service.portals())


@router.get("/portals/{portal_uid}/runs", response_model=RunsResponse)
def list_runs(
    portal_uid: uuid.UUID,
    service: PipelineStatsService = Depends(get_stats_service),
) -> RunsResponse:
    return RunsResponse(runs=service.runs(portal_uid))


@router.get("/runs/{run_uid}/pages", response_model=RunPagesResponse)
def run_pages(
    run_uid: uuid.UUID,
    service: PipelineStatsService = Depends(get_stats_service),
) -> RunPagesResponse:
    result = service.run_pages(run_uid)
    if result is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return result


@router.get("/matching/overview", response_model=MatchOverviewResponse)
def matching_overview(
    service: MatchAdminOverviewService = Depends(get_match_overview_service),
) -> MatchOverviewResponse:
    return service.overview()
