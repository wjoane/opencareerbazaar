from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_session
from app.models.documents import User
from app.schemas.documents import (
    ProfileListResponse,
    ProfileResponse,
    ProfileUpdateRequest,
)
from app.services.documents import (
    ExtractionEnqueueError,
    NoParsedResumeError,
    ProfileFinalizedError,
    ProfileNotFinalizableError,
    ProfileNotFoundError,
    ProfileService,
)
from app.workers.documents_tasks import extract_profile

router = APIRouter(dependencies=[Depends(get_current_user)])


def get_profile_service(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> ProfileService:
    return ProfileService(
        session,
        enqueue_extraction=lambda resume_id, profile_id: extract_profile.delay(
            resume_id, profile_id
        ),
        user_id=user.id,
    )


@router.get("", response_model=ProfileListResponse)
def list_profiles(
    service: ProfileService = Depends(get_profile_service),
) -> ProfileListResponse:
    return ProfileListResponse(
        profiles=[
            ProfileResponse.from_pair(profile, version)
            for profile, version in service.list()
        ]
    )


@router.get("/{profile_id}", response_model=ProfileResponse)
def get_profile(
    profile_id: uuid.UUID, service: ProfileService = Depends(get_profile_service)
) -> ProfileResponse:
    pair = service.get(profile_id)
    if pair is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return ProfileResponse.from_pair(*pair)


@router.patch("/{profile_id}", response_model=ProfileResponse)
def update_profile(
    profile_id: uuid.UUID,
    body: ProfileUpdateRequest,
    service: ProfileService = Depends(get_profile_service),
) -> ProfileResponse:
    try:
        profile, version = service.update(profile_id, body.data)
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    except ProfileFinalizedError as err:
        raise HTTPException(
            status_code=409, detail="Profile is finalized and immutable"
        ) from err
    return ProfileResponse.from_pair(profile, version)


@router.delete("/{profile_id}", status_code=204)
def delete_profile(
    profile_id: uuid.UUID, service: ProfileService = Depends(get_profile_service)
) -> None:
    if not service.soft_delete(profile_id):
        raise HTTPException(status_code=404, detail="Profile not found")


@router.post("/{profile_id}/extract", status_code=202)
def reextract_profile(
    profile_id: uuid.UUID, service: ProfileService = Depends(get_profile_service)
) -> dict[str, str]:
    try:
        service.request_extraction(profile_id)
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    except ProfileFinalizedError as err:
        raise HTTPException(
            status_code=409, detail="Profile is finalized and immutable"
        ) from err
    except NoParsedResumeError as err:
        raise HTTPException(
            status_code=409, detail="Profile has no successfully parsed resume"
        ) from err
    except ExtractionEnqueueError as err:
        raise HTTPException(
            status_code=503, detail="Extraction queue unavailable"
        ) from err
    return {"status": "extraction_enqueued"}


@router.post("/{profile_id}/finalize", response_model=ProfileResponse)
def finalize_profile(
    profile_id: uuid.UUID, service: ProfileService = Depends(get_profile_service)
) -> ProfileResponse:
    try:
        profile, version = service.finalize(profile_id)
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    except ProfileNotFinalizableError as err:
        raise HTTPException(
            status_code=409, detail="Only a ready profile can be finalized"
        ) from err
    return ProfileResponse.from_pair(profile, version)


@router.post("/{profile_id}/duplicate", status_code=201, response_model=ProfileResponse)
def duplicate_profile(
    profile_id: uuid.UUID, service: ProfileService = Depends(get_profile_service)
) -> ProfileResponse:
    try:
        profile, version = service.duplicate(profile_id)
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    return ProfileResponse.from_pair(profile, version)
