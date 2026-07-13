from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_session
from app.models.documents import User
from app.schemas.clusters import ClusterFilters
from app.schemas.matching import MatchFilterResponse
from app.services.matching import (
    InvalidStoredFilterError,
    MatchFilterNotFoundError,
    MatchFilterService,
)
from app.workers.matching_tasks import backfill_profile_matches

router = APIRouter(dependencies=[Depends(get_current_user)])

_STORED_FILTER_INVALID_DETAIL = (
    "Stored match filter is no longer valid; please re-save your match filter"
)


def get_match_filter_service(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> MatchFilterService:
    return MatchFilterService(
        session,
        user_id=user.id,
        enqueue_backfill=lambda profile_id: backfill_profile_matches.delay(
            str(profile_id)
        ),
    )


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
