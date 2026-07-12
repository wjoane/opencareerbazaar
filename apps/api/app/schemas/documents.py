from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.documents import (
    ProfileStatus,
    ProfileVersion,
    Resume,
    ResumeParseStatus,
    UserProfile,
)
from jobfitengine_documents import ProfileData


class ResumeResponse(BaseModel):
    id: uuid.UUID
    original_filename: str
    content_type: str
    file_size_bytes: int
    parse_status: ResumeParseStatus
    parse_error: str | None
    created_at: datetime

    @classmethod
    def from_model(cls, resume: Resume) -> "ResumeResponse":
        return cls(
            id=resume.id,
            original_filename=resume.original_filename,
            content_type=resume.content_type,
            file_size_bytes=resume.file_size_bytes,
            parse_status=resume.parse_status,
            parse_error=resume.parse_error,
            created_at=resume.created_at,
        )


class ProfileResponse(BaseModel):
    id: uuid.UUID
    name: str
    status: ProfileStatus
    version: int | None
    data: ProfileData | None
    finalized_at: datetime | None
    updated_at: datetime

    @classmethod
    def from_pair(
        cls, profile: UserProfile, version: ProfileVersion | None
    ) -> "ProfileResponse":
        return cls(
            id=profile.id,
            name=profile.name,
            status=profile.status,
            version=version.version if version else None,
            data=ProfileData.model_validate(version.data) if version else None,
            finalized_at=profile.finalized_at,
            updated_at=profile.updated_at,
        )


class ProfileListResponse(BaseModel):
    profiles: list[ProfileResponse]


class UploadResumeResponse(BaseModel):
    resume: ResumeResponse
    profile: ProfileResponse


class ProfileUpdateRequest(BaseModel):
    data: ProfileData
