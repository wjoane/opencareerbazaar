from __future__ import annotations

import uuid
from functools import lru_cache

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.config import settings
from app.db.session import get_session
from app.models.documents import User
from app.schemas.documents import ProfileResponse, ResumeResponse, UploadResumeResponse
from app.services.documents import (
    ExtractionEnqueueError,
    ProfileFinalizedError,
    ProfileNotFoundError,
    ResumeService,
    ResumeValidationError,
    StorageUnavailableError,
)
from app.services.object_storage import build_s3_client, ensure_bucket
from app.workers.documents_tasks import extract_profile
from opencareerbazaar_ingestion import S3Client
from opencareerbazaar_shared.logging import get_logger

log = get_logger("documents", "general")

router = APIRouter(dependencies=[Depends(get_current_user)])


@lru_cache(maxsize=1)
def _documents_store() -> S3Client:
    client = build_s3_client()
    ensure_bucket(client, settings.s3_bucket_documents, log)
    return client


def get_resume_service(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> ResumeService:
    return ResumeService(
        session,
        object_store=_documents_store(),
        bucket=settings.s3_bucket_documents,
        max_size_bytes=settings.resume_max_size_mb * 1024 * 1024,
        enqueue_extraction=lambda resume_id, profile_id: extract_profile.delay(
            resume_id, profile_id
        ),
        user_id=user.id,
    )


@router.post("", response_model=UploadResumeResponse, status_code=201)
async def upload_resume(
    file: UploadFile = File(...),
    profile_id: uuid.UUID | None = Form(default=None),
    service: ResumeService = Depends(get_resume_service),
) -> UploadResumeResponse:
    try:
        service.validate_declared_size(file.size)
        data = await file.read()
        resume, profile = service.upload(
            filename=file.filename or "resume",
            content_type=file.content_type or "",
            data=data,
            profile_id=profile_id,
        )
    except ResumeValidationError as err:
        raise HTTPException(
            status_code=422, detail={"reason": err.reason, "message": str(err)}
        ) from err
    except ProfileNotFoundError as err:
        raise HTTPException(status_code=404, detail="Profile not found") from err
    except ProfileFinalizedError as err:
        raise HTTPException(
            status_code=409, detail="Profile is finalized and immutable"
        ) from err
    except StorageUnavailableError as err:
        raise HTTPException(
            status_code=503, detail="Document storage unavailable"
        ) from err
    except ExtractionEnqueueError as err:
        raise HTTPException(
            status_code=503, detail="Extraction queue unavailable"
        ) from err
    return UploadResumeResponse(
        resume=ResumeResponse.from_model(resume),
        profile=ProfileResponse.from_pair(profile, None),
    )


@router.get("/{resume_id}", response_model=ResumeResponse)
def get_resume(
    resume_id: uuid.UUID, service: ResumeService = Depends(get_resume_service)
) -> ResumeResponse:
    resume = service.get(resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail="Resume not found")
    return ResumeResponse.from_model(resume)


@router.delete("/{resume_id}", status_code=204)
def delete_resume(
    resume_id: uuid.UUID, service: ResumeService = Depends(get_resume_service)
) -> None:
    if not service.soft_delete(resume_id):
        raise HTTPException(status_code=404, detail="Resume not found")
