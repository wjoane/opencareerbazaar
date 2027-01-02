from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy.orm import Session

from app.models.documents import (
    ProfileStatus,
    ProfileVersion,
    ProfileVersionSource,
    Resume,
    ResumeParseStatus,
    User,
    UserProfile,
)
from app.workers import documents_tasks
from app.workers.documents_tasks import extract_profile_callable
from opencareerbazaar_documents import ProfileData, ProfileExtractionResult
from opencareerbazaar_llm_gateway import CompletionError


@pytest.fixture()
def stored(db: Session) -> tuple[Resume, UserProfile]:
    user = User(
        email="task@example.com",
        password_hash="$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
    )
    db.add(user)
    db.flush()
    profile = UserProfile(user_id=user.id, name="Main", status=ProfileStatus.EXTRACTING)
    resume = Resume(
        user_id=user.id,
        original_filename="cv.pdf",
        content_type="application/pdf",
        file_size_bytes=1,
        storage_key="k",
        parsed_text="Jane Doe, Engineer at Acme",
        parse_status=ResumeParseStatus.PARSED,
    )
    db.add_all([profile, resume])
    db.commit()
    return resume, profile


class _FakePipeline:
    def __init__(self, result: ProfileExtractionResult | Exception) -> None:
        self._result = result

    def run(self, resume_text: str) -> ProfileExtractionResult:
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def _session_factory(db: Session):
    class _Ctx:
        def __enter__(self):
            return db

        def __exit__(self, *args: object):
            return None

    return lambda: _Ctx()


def test_success_appends_extraction_version(db: Session, stored) -> None:
    resume, profile = stored
    result = ProfileExtractionResult(profile=ProfileData(summary="Engineer"))
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _FakePipeline(result),
    )
    version = db.query(ProfileVersion).filter_by(profile_id=profile.id).one()
    assert version.version == 1
    assert version.source == ProfileVersionSource.EXTRACTION
    assert version.source_resume_id == resume.id
    assert version.data["summary"] == "Engineer"
    assert profile.status == ProfileStatus.READY


def test_permanent_failure_marks_profile_failed(db: Session, stored) -> None:
    resume, profile = stored
    result = ProfileExtractionResult(error="response was not a JSON object")
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _FakePipeline(result),
    )
    assert profile.status == ProfileStatus.EXTRACTION_FAILED
    assert db.query(ProfileVersion).count() == 0


def test_transient_failure_marks_failed_and_reraises(db: Session, stored) -> None:
    resume, profile = stored
    with pytest.raises(CompletionError):
        extract_profile_callable(
            resume_id=str(resume.id),
            profile_id=str(profile.id),
            session_factory=_session_factory(db),
            pipeline_factory=lambda: _FakePipeline(CompletionError("timeout", provider_status=503)),
        )
    assert profile.status == ProfileStatus.EXTRACTION_FAILED
    assert db.query(ProfileVersion).count() == 0


def test_transient_failure_keeps_extracting_while_a_retry_follows(db: Session, stored) -> None:
    resume, profile = stored
    with pytest.raises(CompletionError):
        extract_profile_callable(
            resume_id=str(resume.id),
            profile_id=str(profile.id),
            session_factory=_session_factory(db),
            pipeline_factory=lambda: _FakePipeline(CompletionError("timeout", provider_status=503)),
            will_retry=True,
        )
    assert profile.status == ProfileStatus.EXTRACTING


def test_task_retries_with_growing_waits_and_fails_only_at_the_end(monkeypatch) -> None:
    attempts: list[bool] = []

    def _unavailable(*, will_retry: bool, **_: str) -> None:
        attempts.append(will_retry)
        raise CompletionError("timeout", provider_status=503)

    monkeypatch.setattr(documents_tasks, "extract_profile_callable", _unavailable)
    waits: list[int] = []
    original_retry = documents_tasks.extract_profile.retry

    def _record_wait(*args: object, countdown: int, **kwargs: object) -> object:
        waits.append(countdown)
        return original_retry(*args, countdown=countdown, **kwargs)

    monkeypatch.setattr(documents_tasks.extract_profile, "retry", _record_wait)

    result = documents_tasks.extract_profile.apply(args=("r", "p"))

    assert result.failed()
    assert attempts == [True, True, True, False]
    assert waits[:3] == [15, 30, 60]


def test_missing_resume_marks_failed_without_raising(db: Session, stored) -> None:
    _, profile = stored
    extract_profile_callable(
        resume_id="00000000-0000-0000-0000-00000000dead",
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _FakePipeline(ProfileExtractionResult()),
    )
    assert profile.status == ProfileStatus.EXTRACTION_FAILED


def test_missing_profile_writes_nothing_and_does_not_raise(db: Session, stored) -> None:
    resume, profile = stored
    result = ProfileExtractionResult(profile=ProfileData(summary="Engineer"))
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id="00000000-0000-0000-0000-00000000dead",
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _FakePipeline(result),
    )
    assert profile.status == ProfileStatus.EXTRACTING
    assert db.query(ProfileVersion).count() == 0


def test_unparsed_resume_marks_failed_without_running_pipeline(db: Session, stored) -> None:
    resume, profile = stored
    resume.parsed_text = None
    db.commit()
    result = ProfileExtractionResult(profile=ProfileData(summary="Engineer"))
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _FakePipeline(result),
    )
    assert profile.status == ProfileStatus.EXTRACTION_FAILED
    assert db.query(ProfileVersion).count() == 0


def test_soft_deleted_resume_marks_failed_without_running_pipeline(db: Session, stored) -> None:
    resume, profile = stored
    resume.deleted_at = datetime.now(timezone.utc)
    db.commit()
    result = ProfileExtractionResult(profile=ProfileData(summary="Engineer"))
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _FakePipeline(result),
    )
    assert profile.status == ProfileStatus.EXTRACTION_FAILED
    assert db.query(ProfileVersion).count() == 0


def test_soft_deleted_profile_writes_nothing_and_does_not_raise(db: Session, stored) -> None:
    resume, profile = stored
    profile.deleted_at = datetime.now(timezone.utc)
    db.commit()
    result = ProfileExtractionResult(profile=ProfileData(summary="Engineer"))
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _FakePipeline(result),
    )
    assert profile.status == ProfileStatus.EXTRACTING
    assert db.query(ProfileVersion).count() == 0


class _ClosingPipeline:
    """Finalizes or deletes the profile while the extraction is running."""

    def __init__(
        self, db: Session, profile: UserProfile, closing: dict, outcome: _FakePipeline
    ) -> None:
        self._db = db
        self._profile = profile
        self._closing = closing
        self._outcome = outcome

    def run(self, resume_text: str) -> ProfileExtractionResult:
        for field, value in self._closing.items():
            setattr(self._profile, field, value)
        self._db.commit()
        return self._outcome.run(resume_text)


@pytest.mark.parametrize(
    ("closing", "status"),
    [
        ({"status": ProfileStatus.FINALIZED}, ProfileStatus.FINALIZED),
        ({"deleted_at": datetime.now(timezone.utc)}, ProfileStatus.EXTRACTING),
    ],
)
@pytest.mark.parametrize(
    "result",
    [
        ProfileExtractionResult(profile=ProfileData(summary="late")),
        ProfileExtractionResult(error="unusable response"),
    ],
)
def test_result_is_discarded_when_profile_was_closed_meanwhile(
    db: Session, stored, result: ProfileExtractionResult, closing: dict, status: ProfileStatus
) -> None:
    resume, profile = stored
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: _ClosingPipeline(db, profile, closing, _FakePipeline(result)),
    )
    assert profile.status == status
    assert db.query(ProfileVersion).count() == 0


def test_already_finalized_profile_is_not_extracted(db: Session, stored) -> None:
    resume, profile = stored
    profile.status = ProfileStatus.FINALIZED
    db.commit()
    extract_profile_callable(
        resume_id=str(resume.id),
        profile_id=str(profile.id),
        session_factory=_session_factory(db),
        pipeline_factory=lambda: pytest.fail("pipeline must not run"),
    )
    assert profile.status == ProfileStatus.FINALIZED
