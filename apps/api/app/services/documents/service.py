"""ResumeService and ProfileService: upload validation, storage, versioned profiles.

Uploads are validated (size, declared type, extension, magic bytes) before
any parsing touches the bytes. Originals go to the private documents
bucket; only parsed plain text is stored in Postgres. Profile content is
append-only via ``profile_versions``; the extraction enqueue happens after
commit, so a broker outage cannot lose the stored resume. A failed enqueue
marks the profile ``extraction_failed`` so the re-extract endpoint (and the
UI's retry action, which only appears in that status) can recover it.

Audit events (upload/delete/extract/edit) log ids and sizes only — never
file content, parsed text, or profile data.
"""

from __future__ import annotations

import copy
import uuid
from pathlib import PurePosixPath
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models._utils import _utcnow
from app.models.documents import (
    ProfileSource,
    ProfileStatus,
    ProfileVersion,
    ProfileVersionSource,
    Resume,
    ResumeParseStatus,
    UserProfile,
)
from app.services.documents.object_store import ObjectStore
from opencareerbazaar_documents import (
    DOCX_CONTENT_TYPE,
    PDF_CONTENT_TYPE,
    ProfileData,
    ResumeParseError,
    parse_resume,
)
from opencareerbazaar_shared.logging import get_logger

log = get_logger("documents", "general")

_EXTENSION_BY_TYPE = {PDF_CONTENT_TYPE: ".pdf", DOCX_CONTENT_TYPE: ".docx"}
_MAGIC_BY_TYPE = {PDF_CONTENT_TYPE: b"%PDF-", DOCX_CONTENT_TYPE: b"PK\x03\x04"}

EnqueueExtraction = Callable[[str, str], None]


class ResumeValidationError(Exception):
    """Upload rejected before storage; ``reason`` is a stable code for the API."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class ProfileNotFoundError(LookupError):
    """The referenced profile does not exist, is deleted, or is not owned."""


class StorageUnavailableError(RuntimeError):
    """The object store rejected the original-file write; nothing was committed."""


class NoParsedResumeError(RuntimeError):
    """Extraction was requested for a profile with no successfully parsed resume."""


class ProfileNotFinalizableError(RuntimeError):
    """Finalization was requested for a profile that is not in ``READY`` status."""


class ProfileFinalizedError(RuntimeError):
    """A mutating operation was attempted on a finalized (immutable) profile."""


class ExtractionEnqueueError(RuntimeError):
    """The extraction task could not be queued; the profile is ``extraction_failed``."""


def next_profile_version(session: Session, profile_id: uuid.UUID) -> int:
    """Next append-only version number for *profile_id*.

    Locks the parent profile row (``FOR UPDATE``) first so concurrent
    writers — a Celery extraction racing a manual edit — serialize per
    profile instead of colliding on the unique ``(profile_id, version)``
    constraint. SQLite ignores ``with_for_update``, so the sqlite test
    fixture is unaffected.
    """
    session.execute(
        select(UserProfile).where(UserProfile.id == profile_id).with_for_update()
    )
    current = session.scalar(
        select(func.max(ProfileVersion.version)).where(
            ProfileVersion.profile_id == profile_id
        )
    )
    return (current or 0) + 1


def _lock_editable(session: Session, profile: UserProfile) -> None:
    """Lock *profile* until the next commit and make sure it can still change.

    Another request can finalize or delete the profile after it was loaded.
    """
    session.refresh(profile, with_for_update=True)
    if profile.deleted_at is not None:
        raise ProfileNotFoundError(f"profile {profile.id} not found")
    _reject_if_finalized(profile)


def _reject_if_finalized(profile: UserProfile) -> None:
    if profile.status == ProfileStatus.FINALIZED:
        raise ProfileFinalizedError(f"profile {profile.id} is finalized and immutable")


def _enqueue_extraction(
    session: Session,
    enqueue: EnqueueExtraction,
    profile: UserProfile,
    resume_id: str,
) -> None:
    """Queue the extraction task, degrading a broker outage into a recoverable state.

    The profile is already ``EXTRACTING`` and committed by the time this runs,
    so an unhandled enqueue failure would strand it there forever. Marking it
    ``EXTRACTION_FAILED`` instead puts the profile in the one status from which
    both the re-extract endpoint and the UI's retry action are reachable.
    """
    try:
        enqueue(resume_id, str(profile.id))
    except Exception as err:
        profile_id = str(profile.id)
        profile.status = ProfileStatus.EXTRACTION_FAILED
        session.commit()
        log.error(
            "extraction enqueue failed",
            profile_id=profile_id,
            resume_id=resume_id,
            exc=err,
        )
        raise ExtractionEnqueueError("extraction queue unavailable") from err


class ResumeService:
    def __init__(
        self,
        session: Session,
        *,
        object_store: ObjectStore,
        bucket: str,
        max_size_bytes: int,
        enqueue_extraction: EnqueueExtraction,
        user_id: uuid.UUID,
    ) -> None:
        self._session = session
        self._store = object_store
        self._bucket = bucket
        self._max_size_bytes = max_size_bytes
        self._enqueue = enqueue_extraction
        self._user_id = user_id

    def upload(
        self,
        *,
        filename: str,
        content_type: str,
        data: bytes,
        profile_id: uuid.UUID | None = None,
    ) -> tuple[Resume, UserProfile]:
        self._validate(filename, content_type, data)
        profile = self._resolve_profile(profile_id, filename)
        resume = Resume(
            user_id=self._user_id,
            original_filename=filename,
            content_type=content_type,
            file_size_bytes=len(data),
            storage_key="",
            parse_status=ResumeParseStatus.UPLOADED,
        )
        self._session.add(resume)
        self._session.flush()
        resume.storage_key = (
            f"resumes/{self._user_id}/{resume.id}{_EXTENSION_BY_TYPE[content_type]}"
        )
        self._parse(resume, content_type, data)
        _lock_editable(self._session, profile)
        if resume.parse_status == ResumeParseStatus.PARSED:
            self._store_original(resume, content_type, data)
        self._session.add(ProfileSource(profile_id=profile.id, resume_id=resume.id))
        if resume.parse_status == ResumeParseStatus.PARSED:
            profile.status = ProfileStatus.EXTRACTING
        self._session.commit()
        log.info(
            "resume uploaded",
            resume_id=str(resume.id),
            profile_id=str(profile.id),
            size_bytes=len(data),
            parse_status=str(resume.parse_status),
        )
        if resume.parse_status == ResumeParseStatus.PARSED:
            _enqueue_extraction(self._session, self._enqueue, profile, str(resume.id))
        return resume, profile

    def get(self, resume_id: uuid.UUID) -> Resume | None:
        return self._session.scalars(
            select(Resume).where(
                Resume.id == resume_id,
                Resume.user_id == self._user_id,
                Resume.deleted_at.is_(None),
            )
        ).first()

    def soft_delete(self, resume_id: uuid.UUID) -> bool:
        resume = self.get(resume_id)
        if resume is None:
            return False
        resume.deleted_at = _utcnow()
        self._session.commit()
        log.info("resume deleted", resume_id=str(resume_id))
        return True

    def validate_declared_size(self, size: int | None) -> None:
        """Reject a declared upload size before the body is read.

        Raises the exact same ``file_too_large`` error as the post-read
        check so the client-visible message does not depend on whether a
        size was declared up front.
        """
        if size is not None and size > self._max_size_bytes:
            raise self._file_too_large_error()

    def _file_too_large_error(self) -> ResumeValidationError:
        return ResumeValidationError(
            "file_too_large",
            f"file exceeds the {self._max_size_bytes // (1024 * 1024)} MB limit",
        )

    def _store_original(self, resume: Resume, content_type: str, data: bytes) -> None:
        """Write the original file to the object store, mapping any failure.

        Rolls back the pending resume/profile rows so a storage outage
        never leaves a parsed resume without a stored original; the
        commit in ``upload`` only happens after this succeeds. Files that could
        not be read are of no further use and are never stored.
        """
        try:
            self._store.put_object(
                Bucket=self._bucket,
                Key=resume.storage_key,
                Body=data,
                ContentType=content_type,
            )
        except Exception as err:
            resume_id = str(resume.id)
            self._session.rollback()
            log.error("resume storage write failed", resume_id=resume_id, exc=err)
            raise StorageUnavailableError("document storage unavailable") from err

    def _validate(self, filename: str, content_type: str, data: bytes) -> None:
        if not data:
            raise ResumeValidationError("empty_file", "uploaded file is empty")
        if len(data) > self._max_size_bytes:
            raise self._file_too_large_error()
        expected_extension = _EXTENSION_BY_TYPE.get(content_type)
        if expected_extension is None:
            raise ResumeValidationError(
                "unsupported_type", "only PDF and DOCX resumes are supported"
            )
        if PurePosixPath(filename).suffix.lower() != expected_extension:
            raise ResumeValidationError(
                "extension_mismatch", "file extension does not match its content type"
            )
        if not data.startswith(_MAGIC_BY_TYPE[content_type]):
            raise ResumeValidationError(
                "content_mismatch", "file content does not match its declared type"
            )

    def _resolve_profile(
        self, profile_id: uuid.UUID | None, filename: str
    ) -> UserProfile:
        if profile_id is not None:
            profile = self._session.scalars(
                select(UserProfile).where(
                    UserProfile.id == profile_id,
                    UserProfile.user_id == self._user_id,
                    UserProfile.deleted_at.is_(None),
                )
            ).first()
            if profile is None:
                raise ProfileNotFoundError(f"profile {profile_id} not found")
            _reject_if_finalized(profile)
            return profile
        profile = UserProfile(
            user_id=self._user_id,
            name=PurePosixPath(filename).stem or "New profile",
            status=ProfileStatus.EMPTY,
        )
        self._session.add(profile)
        self._session.flush()
        return profile

    def _parse(self, resume: Resume, content_type: str, data: bytes) -> None:
        try:
            resume.parsed_text = parse_resume(content_type, data)
            resume.parse_status = ResumeParseStatus.PARSED
        except ResumeParseError as err:
            resume.parse_status = ResumeParseStatus.PARSE_FAILED
            resume.parse_error = err.reason
            log.warn(
                "resume parse failed",
                resume_id=str(resume.id),
                reason=err.reason,
            )


class ProfileService:
    def __init__(
        self,
        session: Session,
        *,
        enqueue_extraction: EnqueueExtraction,
        user_id: uuid.UUID ,
    ) -> None:
        self._session = session
        self._enqueue = enqueue_extraction
        self._user_id = user_id

    def list(self) -> list[tuple[UserProfile, ProfileVersion | None]]:
        profiles = self._session.scalars(
            select(UserProfile)
            .where(
                UserProfile.user_id == self._user_id,
                UserProfile.deleted_at.is_(None),
            )
            .order_by(UserProfile.created_at)
        ).all()
        return [(profile, self._current_version(profile.id)) for profile in profiles]

    def get(
        self, profile_id: uuid.UUID
    ) -> tuple[UserProfile, ProfileVersion | None] | None:
        profile = self._owned_profile(profile_id)
        if profile is None:
            return None
        return profile, self._current_version(profile_id)

    def update(
        self, profile_id: uuid.UUID, data: ProfileData
    ) -> tuple[UserProfile, ProfileVersion]:
        profile = self._owned_profile(profile_id)
        if profile is None:
            raise ProfileNotFoundError(f"profile {profile_id} not found")
        _lock_editable(self._session, profile)
        version = ProfileVersion(
            profile_id=profile.id,
            version=next_profile_version(self._session, profile.id),
            data=data.model_dump(mode="json"),
            source=ProfileVersionSource.MANUAL_EDIT,
        )
        profile.status = ProfileStatus.READY
        self._session.add(version)
        self._session.commit()
        log.info(
            "profile edited", profile_id=str(profile_id), version=version.version
        )
        return profile, version

    def request_extraction(self, profile_id: uuid.UUID) -> None:
        profile = self._owned_profile(profile_id)
        if profile is None:
            raise ProfileNotFoundError(f"profile {profile_id} not found")
        _lock_editable(self._session, profile)
        resume = self._session.scalars(
            select(Resume)
            .join(ProfileSource, ProfileSource.resume_id == Resume.id)
            .where(
                ProfileSource.profile_id == profile_id,
                Resume.deleted_at.is_(None),
                Resume.parse_status == ResumeParseStatus.PARSED,
            )
            .order_by(Resume.created_at.desc())
        ).first()
        if resume is None:
            raise NoParsedResumeError(
                f"profile {profile_id} has no successfully parsed resume"
            )
        profile.status = ProfileStatus.EXTRACTING
        self._session.commit()
        log.info(
            "profile extraction requested",
            profile_id=str(profile_id),
            resume_id=str(resume.id),
        )
        _enqueue_extraction(self._session, self._enqueue, profile, str(resume.id))

    def finalize(
        self, profile_id: uuid.UUID
    ) -> tuple[UserProfile, ProfileVersion | None]:
        """Freeze a ``READY`` profile into the immutable ``FINALIZED`` state.

        Only ``READY`` profiles are finalizable; any other status (including
        an already-finalized profile) raises ``ProfileNotFinalizableError``.
        """
        profile = self._owned_profile(profile_id)
        if profile is None:
            raise ProfileNotFoundError(f"profile {profile_id} not found")
        self._session.refresh(profile, with_for_update=True)
        if profile.status != ProfileStatus.READY:
            raise ProfileNotFinalizableError(
                f"profile {profile_id} is {profile.status}, not ready"
            )
        profile.status = ProfileStatus.FINALIZED
        profile.finalized_at = _utcnow()
        self._session.commit()
        log.info("profile finalized", profile_id=str(profile_id))
        return profile, self._current_version(profile_id)

    def duplicate(
        self, profile_id: uuid.UUID
    ) -> tuple[UserProfile, ProfileVersion]:
        """Fork a profile into a fresh, editable ``READY`` copy owned by the same user.

        Copies the source's latest version data as version 1 (source
        ``MANUAL_EDIT``) and its ``profile_sources`` links. The primary use is
        iterating on a finalized profile without mutating the immutable
        original.
        """
        profile = self._owned_profile(profile_id)
        if profile is None:
            raise ProfileNotFoundError(f"profile {profile_id} not found")
        source_version = self._current_version(profile_id)
        if source_version is None:
            raise ProfileNotFoundError(f"profile {profile_id} has no content to copy")
        copied = UserProfile(
            user_id=self._user_id,
            name=f"{profile.name} (copy)",
            status=ProfileStatus.READY,
        )
        self._session.add(copied)
        self._session.flush()
        copied_version = ProfileVersion(
            profile_id=copied.id,
            version=1,
            data=copy.deepcopy(source_version.data),
            source=ProfileVersionSource.MANUAL_EDIT,
        )
        self._session.add(copied_version)
        for link in self._session.scalars(
            select(ProfileSource).where(ProfileSource.profile_id == profile_id)
        ).all():
            self._session.add(
                ProfileSource(profile_id=copied.id, resume_id=link.resume_id)
            )
        self._session.commit()
        log.info(
            "profile duplicated",
            profile_id=str(profile_id),
            copy_profile_id=str(copied.id),
        )
        return copied, copied_version

    def soft_delete(self, profile_id: uuid.UUID) -> bool:
        """Delete the profile and the resumes no other live profile uses.

        Duplicates share their source's resumes, so those stay until the last
        profile built from them is deleted.
        """
        profile = self._owned_profile(profile_id)
        if profile is None:
            return False
        now = _utcnow()
        profile.deleted_at = now
        self._session.flush()
        used_elsewhere = (
            select(ProfileSource.resume_id)
            .join(UserProfile, UserProfile.id == ProfileSource.profile_id)
            .where(UserProfile.deleted_at.is_(None))
        )
        orphaned = self._session.scalars(
            select(Resume)
            .join(ProfileSource, ProfileSource.resume_id == Resume.id)
            .where(
                ProfileSource.profile_id == profile_id,
                Resume.deleted_at.is_(None),
                Resume.id.not_in(used_elsewhere),
            )
        ).all()
        for resume in orphaned:
            resume.deleted_at = now
        self._session.commit()
        log.info(
            "profile deleted", profile_id=str(profile_id), resumes=len(orphaned)
        )
        return True

    def _owned_profile(self, profile_id: uuid.UUID) -> UserProfile | None:
        return self._session.scalars(
            select(UserProfile).where(
                UserProfile.id == profile_id,
                UserProfile.user_id == self._user_id,
                UserProfile.deleted_at.is_(None),
            )
        ).first()

    def _current_version(self, profile_id: uuid.UUID) -> ProfileVersion | None:
        return self._session.scalars(
            select(ProfileVersion)
            .where(ProfileVersion.profile_id == profile_id)
            .order_by(ProfileVersion.version.desc())
        ).first()
