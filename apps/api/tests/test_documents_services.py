from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.models.documents import (
    ProfileSource,
    ProfileStatus,
    ProfileVersionSource,
    Resume,
    ResumeParseStatus,
    User,
    UserProfile,
)
from app.services.documents.service import (
    NoParsedResumeError,
    ProfileFinalizedError,
    ProfileNotFinalizableError,
    ProfileNotFoundError,
    ProfileService,
    ResumeService,
    ResumeValidationError,
    next_profile_version,
)
from jobfitengine_documents import PDF_CONTENT_TYPE, ProfileData

PDF_BYTES = b"%PDF-1.4 minimal but with magic bytes and no real structure"


class FakeStore:
    def __init__(self) -> None:
        self.puts: list[tuple[str, str, int]] = []

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str):
        self.puts.append((Bucket, Key, len(Body)))


@pytest.fixture()
def user(db: Session) -> User:
    row = User(
        email="svc@example.com",
        password_hash="$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
    )
    db.add(row)
    db.commit()
    return row


def _service(db: Session, user: User, enqueued: list) -> ResumeService:
    return ResumeService(
        db,
        object_store=FakeStore(),
        bucket="test-bucket",
        max_size_bytes=1024 * 1024,
        enqueue_extraction=lambda resume_id, profile_id: enqueued.append((resume_id, profile_id)),
        user_id=user.id,
    )


def test_upload_rejects_empty_file(db: Session, user: User) -> None:
    with pytest.raises(ResumeValidationError) as excinfo:
        _service(db, user, []).upload(
            filename="cv.pdf", content_type=PDF_CONTENT_TYPE, data=b""
        )
    assert excinfo.value.reason == "empty_file"


def test_upload_rejects_oversized_file(db: Session, user: User) -> None:
    service = ResumeService(
        db, object_store=FakeStore(), bucket="b", max_size_bytes=10,
        enqueue_extraction=lambda *a: None, user_id=user.id,
    )
    with pytest.raises(ResumeValidationError) as excinfo:
        service.upload(filename="cv.pdf", content_type=PDF_CONTENT_TYPE, data=PDF_BYTES)
    assert excinfo.value.reason == "file_too_large"


def test_upload_rejects_unsupported_type(db: Session, user: User) -> None:
    with pytest.raises(ResumeValidationError) as excinfo:
        _service(db, user, []).upload(
            filename="cv.txt", content_type="text/plain", data=b"hello"
        )
    assert excinfo.value.reason == "unsupported_type"


def test_upload_rejects_extension_mismatch(db: Session, user: User) -> None:
    with pytest.raises(ResumeValidationError) as excinfo:
        _service(db, user, []).upload(
            filename="cv.docx", content_type=PDF_CONTENT_TYPE, data=PDF_BYTES
        )
    assert excinfo.value.reason == "extension_mismatch"


def test_upload_rejects_wrong_magic_bytes(db: Session, user: User) -> None:
    with pytest.raises(ResumeValidationError) as excinfo:
        _service(db, user, []).upload(
            filename="cv.pdf", content_type=PDF_CONTENT_TYPE, data=b"MZ\x90\x00 executable"
        )
    assert excinfo.value.reason == "content_mismatch"


def test_upload_parse_failure_records_reason_and_skips_extraction(
    db: Session, user: User
) -> None:
    enqueued: list = []
    resume, profile = _service(db, user, enqueued).upload(
        filename="cv.pdf", content_type=PDF_CONTENT_TYPE, data=PDF_BYTES
    )
    assert resume.parse_status == ResumeParseStatus.PARSE_FAILED
    assert resume.parse_error == "corrupt_file"
    assert profile.status == ProfileStatus.EMPTY
    assert enqueued == []


def test_upload_happy_path_creates_profile_and_enqueues(db: Session, user: User) -> None:
    import sys
    sys.path.insert(0, "/packages/documents/tests")
    from fixtures import pdf_with_text

    enqueued: list = []
    resume, profile = _service(db, user, enqueued).upload(
        filename="cv.pdf", content_type=PDF_CONTENT_TYPE,
        data=pdf_with_text("Jane Doe Senior Engineer"),
    )
    assert resume.parse_status == ResumeParseStatus.PARSED
    assert "Jane Doe" in (resume.parsed_text or "")
    assert resume.storage_key.startswith(f"resumes/{user.id}/")
    assert profile.status == ProfileStatus.EXTRACTING
    assert enqueued == [(str(resume.id), str(profile.id))]
    links = db.query(ProfileSource).filter_by(profile_id=profile.id).all()
    assert [link.resume_id for link in links] == [resume.id]


def test_upload_into_missing_profile_raises(db: Session, user: User) -> None:
    with pytest.raises(ProfileNotFoundError):
        _service(db, user, []).upload(
            filename="cv.pdf", content_type=PDF_CONTENT_TYPE, data=PDF_BYTES,
            profile_id=uuid.uuid4(),
        )


def test_profile_update_appends_versions(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    from app.models.documents import UserProfile

    profile = UserProfile(user_id=user.id, name="Main")
    db.add(profile)
    db.commit()

    _, v1 = service.update(profile.id, ProfileData(summary="first"))
    _, v2 = service.update(profile.id, ProfileData(summary="second"))
    assert (v1.version, v2.version) == (1, 2)
    assert v2.source == ProfileVersionSource.MANUAL_EDIT
    assert next_profile_version(db, profile.id) == 3

    got_profile, got_version = service.get(profile.id)
    assert got_profile.status == ProfileStatus.READY
    assert got_version.version == 2
    assert got_version.data["summary"] == "second"


def test_request_extraction_without_parsed_resume_raises(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    from app.models.documents import UserProfile

    profile = UserProfile(user_id=user.id, name="Main")
    db.add(profile)
    db.commit()
    with pytest.raises(NoParsedResumeError):
        service.request_extraction(profile.id)


def _ready_profile(db: Session, service: ProfileService, user: User) -> UserProfile:
    profile = UserProfile(user_id=user.id, name="Main")
    db.add(profile)
    db.commit()
    service.update(profile.id, ProfileData(summary="first"))
    return profile


def test_finalize_non_ready_profile_raises(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    profile = UserProfile(user_id=user.id, name="Empty")
    db.add(profile)
    db.commit()
    with pytest.raises(ProfileNotFinalizableError):
        service.finalize(profile.id)


def test_finalize_sets_status_and_timestamp(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    profile = _ready_profile(db, service, user)
    finalized, version = service.finalize(profile.id)
    assert finalized.status == ProfileStatus.FINALIZED
    assert finalized.finalized_at is not None
    assert version.version == 1


def test_finalize_twice_raises(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    profile = _ready_profile(db, service, user)
    service.finalize(profile.id)
    with pytest.raises(ProfileNotFinalizableError):
        service.finalize(profile.id)


def test_update_on_finalized_profile_raises(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    profile = _ready_profile(db, service, user)
    service.finalize(profile.id)
    with pytest.raises(ProfileFinalizedError):
        service.update(profile.id, ProfileData(summary="second"))


def test_request_extraction_on_finalized_profile_raises(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    profile = _ready_profile(db, service, user)
    service.finalize(profile.id)
    with pytest.raises(ProfileFinalizedError):
        service.request_extraction(profile.id)


def test_duplicate_creates_editable_copy_and_leaves_original_finalized(
    db: Session, user: User
) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    profile = _ready_profile(db, service, user)
    resume = Resume(
        user_id=user.id,
        original_filename="cv.pdf",
        content_type=PDF_CONTENT_TYPE,
        file_size_bytes=1,
        storage_key="resumes/x/cv.pdf",
        parse_status=ResumeParseStatus.PARSED,
    )
    db.add(resume)
    db.flush()
    db.add(ProfileSource(profile_id=profile.id, resume_id=resume.id))
    db.commit()
    original, source_version = service.finalize(profile.id)

    copy_profile, copy_version = service.duplicate(profile.id)

    assert copy_profile.id != original.id
    assert copy_profile.user_id == user.id
    assert copy_profile.name == "Main (copy)"
    assert copy_profile.status == ProfileStatus.READY
    assert copy_version.version == 1
    assert copy_version.source == ProfileVersionSource.MANUAL_EDIT
    assert copy_version.data == source_version.data

    db.refresh(original)
    assert original.status == ProfileStatus.FINALIZED

    copied_links = db.query(ProfileSource).filter_by(profile_id=copy_profile.id).all()
    assert [link.resume_id for link in copied_links] == [resume.id]


def test_duplicate_missing_profile_raises(db: Session, user: User) -> None:
    service = ProfileService(db, enqueue_extraction=lambda *a: None, user_id=user.id)
    with pytest.raises(ProfileNotFoundError):
        service.duplicate(uuid.uuid4())
