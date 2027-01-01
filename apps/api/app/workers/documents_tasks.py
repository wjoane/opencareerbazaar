"""Celery task extracting a structured profile from a parsed resume (M23).

Failure policy mirrors the enhancement task:
- Permanent setup errors (vanished resume/profile row, no parsed text) mark
  the profile ``extraction_failed`` without re-raising — retrying cannot fix
  them.
- A permanent pipeline failure (non-JSON reply, schema-invalid payload, 4xx)
  is returned by the pipeline as a failed result: profile marked
  ``extraction_failed``, no retry.
- A transient gateway failure re-raises for Celery autoretry after 15, 30 and
  60 seconds, long enough to bridge a gateway restart. The profile stays
  ``extracting`` between attempts and becomes ``extraction_failed`` after the
  last one; the UI's re-extract action is then the manual recovery path.

Never log resume text or extracted profile content — ids and statuses only.
"""

from __future__ import annotations

import uuid
from typing import Callable, Protocol

from celery import Task
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.models.documents import (
    ProfileStatus,
    ProfileVersion,
    ProfileVersionSource,
    Resume,
    UserProfile,
)
from app.services.documents import next_profile_version
from app.workers.celery_app import celery_app
from opencareerbazaar_documents import ProfileExtractionPipeline, ProfileExtractionResult
from opencareerbazaar_llm_gateway import LiteLLMCompletionClient
from opencareerbazaar_shared.logging import get_logger

log = get_logger("documents", "general")


class _TargetMissing(RuntimeError):
    """Resume or profile row is gone / unusable; retrying cannot fix it."""


class _Pipeline(Protocol):
    def run(self, _resume_text: str, /) -> ProfileExtractionResult: ...


def _default_pipeline_factory() -> ProfileExtractionPipeline:
    client = LiteLLMCompletionClient(
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_master_key,
        timeout_seconds=settings.llm_completion_timeout_seconds,
    )
    return ProfileExtractionPipeline(
        completion_client=client,
        completion_model=settings.default_chat_model,
        timeout_seconds=settings.llm_completion_timeout_seconds,
    )


def _load(
    s: Session, resume_id: uuid.UUID, profile_id: uuid.UUID
) -> tuple[Resume, UserProfile]:
    """Load the resume/profile pair, honoring soft deletion like the service layer.

    A soft-deleted profile is treated as missing: there is nothing to mark
    failed. A soft-deleted (or otherwise unusable) resume is treated the same
    as a missing resume — the profile is marked ``extraction_failed`` rather
    than running the deleted resume's text through the LLM.
    """
    resume = s.get(Resume, resume_id)
    profile = s.get(UserProfile, profile_id)
    if profile is None or profile.deleted_at is not None:
        raise _TargetMissing(f"profile {profile_id} not found")
    if (
        resume is None
        or resume.deleted_at is not None
        or not (resume.parsed_text or "").strip()
    ):
        _mark_failed(s, profile)
        raise _TargetMissing(f"resume {resume_id} not found or has no parsed text")
    return resume, profile


def _closed_meanwhile(s: Session, profile: UserProfile) -> bool:
    """Whether *profile* is finalized or deleted in the database right now.

    The user can delete a profile while its extraction is still running, or
    finalize it: a manual edit makes it ``ready`` before the result arrives. The
    row is locked so the answer holds until the caller commits.
    """
    s.refresh(profile, with_for_update=True)
    deleted = profile.deleted_at is not None
    if not deleted and profile.status != ProfileStatus.FINALIZED:
        return False
    s.commit()
    log.warn(
        "profile extraction discarded",
        profile_id=str(profile.id),
        reason="deleted" if deleted else "finalized",
    )
    return True


def _mark_failed(s: Session, profile: UserProfile) -> None:
    if _closed_meanwhile(s, profile):
        return
    profile.status = ProfileStatus.EXTRACTION_FAILED
    s.commit()


def extract_profile_callable(
    *,
    resume_id: str,
    profile_id: str,
    session_factory: Callable[[], Session] | None = None,
    pipeline_factory: Callable[[], _Pipeline] | None = None,
    will_retry: bool = False,
) -> None:
    session_factory = session_factory or get_session_factory()
    pipeline_factory = pipeline_factory or _default_pipeline_factory
    resume_uid = uuid.UUID(resume_id)
    profile_uid = uuid.UUID(profile_id)

    with session_factory() as s:
        try:
            resume, profile = _load(s, resume_uid, profile_uid)
        except _TargetMissing as exc:
            log.error(
                "profile extraction target missing (no retry)",
                resume_id=resume_id,
                profile_id=profile_id,
                exc=exc,
            )
            return
        if _closed_meanwhile(s, profile):
            return
        profile.status = ProfileStatus.EXTRACTING
        s.commit()
        try:
            result = pipeline_factory().run(resume.parsed_text or "")
        except Exception as exc:
            s.rollback()
            if not will_retry:
                _mark_failed(s, profile)
            log.error(
                "profile extraction failed",
                profile_id=profile_id,
                will_retry=will_retry,
                exc=exc,
            )
            raise
        if result.profile is None:
            _mark_failed(s, profile)
            log.warn(
                "profile extraction failed permanently",
                profile_id=profile_id,
                reason=result.error,
            )
            return
        if _closed_meanwhile(s, profile):
            return
        version = ProfileVersion(
            profile_id=profile.id,
            version=next_profile_version(s, profile.id),
            data=result.profile.model_dump(mode="json"),
            source=ProfileVersionSource.EXTRACTION,
            source_resume_id=resume.id,
        )
        profile.status = ProfileStatus.READY
        s.add(version)
        s.commit()
        log.info(
            "profile extraction stored",
            profile_id=profile_id,
            version=version.version,
            model=result.model,
            latency_ms=result.latency_ms,
        )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.documents_tasks.extract_profile",
    autoretry_for=(Exception,),
    retry_backoff=15,
    retry_jitter=False,
    max_retries=3,
    bind=True,
)
def extract_profile(self: Task, resume_id: str, profile_id: str) -> None:
    extract_profile_callable(
        resume_id=resume_id,
        profile_id=profile_id,
        will_retry=self.request.retries < (self.max_retries or 0),
    )
