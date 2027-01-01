from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_session
from app.models.documents import User
from app.schemas.clusters import ClusterFilters, ClusterPage
from app.schemas.matching import (
    MatchFeedbackRequest,
    MatchFeedbackResponse,
    MatchFilterResponse,
    MatchListResponse,
    MatchStatsResponse,
)
from app.services.matching import (
    InvalidStoredFilterError,
    MatchFeedbackService,
    MatchFilterNotFoundError,
    MatchFilterService,
    MatchQueryService,
    MatchScoreNotFoundError,
    MatchScoringDispatchService,
    ProfileNotFoundError,
    SubscoresUnavailableError,
)
from app.workers.matching_tasks import enqueue_score_match
from opencareerbazaar_matching import NoScorableDimensionsError

router = APIRouter(dependencies=[Depends(get_current_user)])

_STORED_FILTER_INVALID_DETAIL = (
    "Stored match filter is no longer valid; please re-save your match filter"
)


def get_match_filter_service(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> MatchFilterService:
    dispatch = MatchScoringDispatchService(session, enqueue_score=enqueue_score_match)
    return MatchFilterService(
        session, user_id=user.id, enqueue_backfill=dispatch.backfill_profile
    )


def get_match_query_service(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> MatchQueryService:
    return MatchQueryService(session, user_id=user.id)


def get_match_feedback_service(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> MatchFeedbackService:
    return MatchFeedbackService(session, user_id=user.id)


@router.get("/{profile_id}/match-filter", response_model=MatchFilterResponse)
def get_match_filter(
    profile_id: uuid.UUID,
    service: MatchFilterService = Depends(get_match_filter_service),
) -> MatchFilterResponse:
    try:
        model, filters = service.get(profile_id)
    except MatchFilterNotFoundError as err:
        raise HTTPException(status_code=404, detail="Match filter not found") from err
    except InvalidStoredFilterError as err:
        raise HTTPException(
            status_code=422, detail=_STORED_FILTER_INVALID_DETAIL
        ) from err
    return MatchFilterResponse.from_model(model, filters)


@router.put("/{profile_id}/match-filter", response_model=MatchFilterResponse)
def put_match_filter(
    profile_id: uuid.UUID,
    filters: ClusterFilters,
    service: MatchFilterService = Depends(get_match_filter_service),
) -> MatchFilterResponse:
    try:
        model, stored = service.put(profile_id, filters)
    except MatchFilterNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    return MatchFilterResponse.from_model(model, stored)


@router.delete("/{profile_id}/match-filter", status_code=204)
def delete_match_filter(
    profile_id: uuid.UUID,
    service: MatchFilterService = Depends(get_match_filter_service),
) -> None:
    try:
        service.delete(profile_id)
    except MatchFilterNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err


@router.get("/{profile_id}/matches", response_model=MatchListResponse)
def list_matches(
    profile_id: uuid.UUID,
    include_dismissed: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: MatchQueryService = Depends(get_match_query_service),
) -> MatchListResponse:
    try:
        return service.list_matches(
            profile_id,
            page=ClusterPage(limit=limit, offset=offset),
            include_dismissed=include_dismissed,
        )
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    except InvalidStoredFilterError as err:
        raise HTTPException(
            status_code=422, detail=_STORED_FILTER_INVALID_DETAIL
        ) from err


@router.get("/{profile_id}/matches/stats", response_model=MatchStatsResponse)
def matches_stats(
    profile_id: uuid.UUID,
    service: MatchQueryService = Depends(get_match_query_service),
) -> MatchStatsResponse:
    try:
        return service.stats(profile_id)
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err


@router.post(
    "/{profile_id}/matches/{cluster_id}/feedback",
    response_model=MatchFeedbackResponse,
)
def set_match_feedback(
    profile_id: uuid.UUID,
    cluster_id: uuid.UUID,
    body: MatchFeedbackRequest,
    service: MatchFeedbackService = Depends(get_match_feedback_service),
) -> MatchFeedbackResponse:
    try:
        score = service.set_feedback(profile_id, cluster_id, body.feedback)
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    except MatchScoreNotFoundError as err:
        raise HTTPException(status_code=404, detail="Match score not found") from err
    except SubscoresUnavailableError as err:
        raise HTTPException(
            status_code=409,
            detail="Cannot clear feedback: no subscores to recompute the score from",
        ) from err
    except NoScorableDimensionsError as err:
        raise HTTPException(
            status_code=409,
            detail="Cannot clear feedback: preserved subscores have no scorable dimension",
        ) from err
    return MatchFeedbackResponse.from_score(score)
