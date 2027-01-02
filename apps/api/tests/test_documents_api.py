from __future__ import annotations

import sys
import uuid

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_session
from app.main import app
from app.models.documents import Resume, User, UserProfile
from app.routers.profiles import get_profile_service
from app.routers.resumes import get_resume_service
from app.services.documents import ProfileService, ResumeService

from _support import create_user_with_session

sys.path.insert(0, "/packages/documents/tests")
from fixtures import docx_with_text  # noqa: E402

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class FakeStore:
    def put_object(self, *, Bucket, Key, Body, ContentType):
        return None


@pytest.fixture()
def client(db: Session):
    """Authenticated client + service overrides that fake only object storage.

    ``user_id`` is threaded from the real ``get_current_user`` dependency
    (like production wiring does), not hardcoded to a single user, so tests
    using two different session cookies genuinely exercise per-user scoping.
    """
    _, token = create_user_with_session(db, email="api@example.com")

    enqueued: list[tuple[str, str]] = []

    def _resume_service(current_user: User = Depends(get_current_user)):
        return ResumeService(
            db,
            object_store=FakeStore(),
            bucket="test",
            max_size_bytes=1024 * 1024,
            enqueue_extraction=lambda r, p: enqueued.append((r, p)),
            user_id=current_user.id,
        )

    def _profile_service(current_user: User = Depends(get_current_user)):
        return ProfileService(
            db, enqueue_extraction=lambda r, p: enqueued.append((r, p)), user_id=current_user.id
        )

    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_resume_service] = _resume_service
    app.dependency_overrides[get_profile_service] = _profile_service
    try:
        test_client = TestClient(app)
        test_client.cookies.set("ocb_session", token)
        yield test_client, enqueued
    finally:
        app.dependency_overrides.clear()


def _upload(client: TestClient) -> dict:
    data = docx_with_text(["Jane Doe", "Engineer at Acme since 2020"])
    response = client.post(
        "/api/v1/resumes",
        files={"file": ("cv.docx", data, DOCX_TYPE)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_upload_parses_and_enqueues(client) -> None:
    test_client, enqueued = client
    body = _upload(test_client)
    assert body["resume"]["parse_status"] == "parsed"
    assert body["profile"]["status"] == "extracting"
    assert len(enqueued) == 1


def test_upload_rejects_bad_type(client) -> None:
    test_client, _ = client
    response = test_client.post("/api/v1/resumes", files={"file": ("cv.txt", b"hi", "text/plain")})
    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "unsupported_type"


def test_get_resume_and_missing_404(client) -> None:
    test_client, _ = client
    body = _upload(test_client)
    ok = test_client.get(f"/api/v1/resumes/{body['resume']['id']}")
    assert ok.status_code == 200
    missing = test_client.get(f"/api/v1/resumes/{uuid.uuid4()}")
    assert missing.status_code == 404


def test_delete_resume_soft(client) -> None:
    test_client, _ = client
    body = _upload(test_client)
    assert test_client.delete(f"/api/v1/resumes/{body['resume']['id']}").status_code == 204
    assert test_client.get(f"/api/v1/resumes/{body['resume']['id']}").status_code == 404


def test_profile_patch_and_get(client) -> None:
    test_client, _ = client
    profile_id = _upload(test_client)["profile"]["id"]
    patch = test_client.patch(
        f"/api/v1/profiles/{profile_id}",
        json={"data": {"summary": "Hand-edited summary", "skills": ["python"]}},
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["version"] == 1
    assert patch.json()["data"]["summary"] == "Hand-edited summary"

    got = test_client.get(f"/api/v1/profiles/{profile_id}")
    assert got.status_code == 200
    assert got.json()["status"] == "ready"

    listed = test_client.get("/api/v1/profiles")
    assert listed.status_code == 200
    assert [p["id"] for p in listed.json()["profiles"]] == [profile_id]


def test_reextract_endpoint(client) -> None:
    test_client, enqueued = client
    profile_id = _upload(test_client)["profile"]["id"]
    enqueued.clear()
    response = test_client.post(f"/api/v1/profiles/{profile_id}/extract")
    assert response.status_code == 202
    assert len(enqueued) == 1


def test_reextract_without_resume_is_409(client, db: Session) -> None:
    test_client, _ = client
    from app.models.documents import UserProfile

    user = db.query(User).filter_by(email="api@example.com").one()
    profile = UserProfile(user_id=user.id, name="Empty")
    db.add(profile)
    db.commit()
    response = test_client.post(f"/api/v1/profiles/{profile.id}/extract")
    assert response.status_code == 409


@pytest.mark.parametrize(
    ("date", "status"),
    [
        ("2020-03", 200),
        ("2020", 200),
        (None, 200),
        ("2020-13", 422),
        ("March 2020", 422),
        ("", 422),
    ],
)
def test_profile_patch_checks_work_dates(client, date: str | None, status: int) -> None:
    test_client, _ = client
    profile_id = _upload(test_client)["profile"]["id"]
    patch = test_client.patch(
        f"/api/v1/profiles/{profile_id}",
        json={"data": {"work_experience": [{"title": "Engineer", "end_date": date}]}},
    )
    assert patch.status_code == status, patch.text


def _ready_profile_id(test_client: TestClient) -> str:
    profile_id = _upload(test_client)["profile"]["id"]
    patch = test_client.patch(f"/api/v1/profiles/{profile_id}", json={"data": {"summary": "ready"}})
    assert patch.status_code == 200, patch.text
    return profile_id


def test_finalize_ready_profile_then_immutable(client) -> None:
    test_client, _ = client
    profile_id = _ready_profile_id(test_client)

    finalize = test_client.post(f"/api/v1/profiles/{profile_id}/finalize")
    assert finalize.status_code == 200, finalize.text
    assert finalize.json()["status"] == "finalized"
    assert finalize.json()["finalized_at"] is not None

    patch = test_client.patch(f"/api/v1/profiles/{profile_id}", json={"data": {"summary": "edit"}})
    assert patch.status_code == 409

    extract = test_client.post(f"/api/v1/profiles/{profile_id}/extract")
    assert extract.status_code == 409

    upload = test_client.post(
        "/api/v1/resumes",
        files={"file": ("cv.docx", docx_with_text(["New resume"]), DOCX_TYPE)},
        data={"profile_id": profile_id},
    )
    assert upload.status_code == 409


def test_delete_profile(client) -> None:
    test_client, _ = client
    profile_id = _ready_profile_id(test_client)
    assert test_client.delete(f"/api/v1/profiles/{profile_id}").status_code == 204
    assert test_client.get(f"/api/v1/profiles/{profile_id}").status_code == 404
    assert test_client.delete(f"/api/v1/profiles/{profile_id}").status_code == 404


def test_finalize_non_ready_profile_is_409(client) -> None:
    test_client, _ = client
    profile_id = _upload(test_client)["profile"]["id"]
    response = test_client.post(f"/api/v1/profiles/{profile_id}/finalize")
    assert response.status_code == 409


def test_finalize_twice_is_409(client) -> None:
    test_client, _ = client
    profile_id = _ready_profile_id(test_client)
    assert test_client.post(f"/api/v1/profiles/{profile_id}/finalize").status_code == 200
    assert test_client.post(f"/api/v1/profiles/{profile_id}/finalize").status_code == 409


def test_duplicate_returns_201_ready_copy(client) -> None:
    test_client, _ = client
    profile_id = _ready_profile_id(test_client)
    assert test_client.post(f"/api/v1/profiles/{profile_id}/finalize").status_code == 200

    response = test_client.post(f"/api/v1/profiles/{profile_id}/duplicate")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["id"] != profile_id
    assert body["status"] == "ready"
    assert body["data"]["summary"] == "ready"
    assert body["version"] == 1


class UploadNeverReachedService(ResumeService):
    def upload(self, *, filename, content_type, data, profile_id=None):
        raise AssertionError("upload must not be reached when the declared size is oversized")


def test_upload_declared_size_precheck_rejects(client, db: Session) -> None:
    test_client, _ = client
    user = db.query(User).filter_by(email="api@example.com").one()
    app.dependency_overrides[get_resume_service] = lambda: UploadNeverReachedService(
        db,
        object_store=FakeStore(),
        bucket="test",
        max_size_bytes=1024,
        enqueue_extraction=lambda r, p: None,
        user_id=user.id,
    )
    oversized = b"PK\x03\x04" + b"0" * 2048
    response = test_client.post(
        "/api/v1/resumes", files={"file": ("cv.docx", oversized, DOCX_TYPE)}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "file_too_large"
    assert db.query(Resume).count() == 0


def test_upload_unknown_profile_is_404(client) -> None:
    test_client, _ = client
    data = docx_with_text(["Jane Doe"])
    response = test_client.post(
        "/api/v1/resumes",
        files={"file": ("cv.docx", data, DOCX_TYPE)},
        data={"profile_id": str(uuid.uuid4())},
    )
    assert response.status_code == 404


class FailingStore:
    def put_object(self, *, Bucket, Key, Body, ContentType):
        raise RuntimeError("storage down")


def test_upload_storage_failure_is_503_without_committed_rows(client, db: Session) -> None:
    test_client, _ = client
    user = db.query(User).filter_by(email="api@example.com").one()
    app.dependency_overrides[get_resume_service] = lambda: ResumeService(
        db,
        object_store=FailingStore(),
        bucket="test",
        max_size_bytes=1024 * 1024,
        enqueue_extraction=lambda r, p: None,
        user_id=user.id,
    )
    data = docx_with_text(["Jane Doe"])
    response = test_client.post("/api/v1/resumes", files={"file": ("cv.docx", data, DOCX_TYPE)})
    assert response.status_code == 503
    assert response.json()["detail"] == "Document storage unavailable"
    assert db.query(Resume).count() == 0


def test_upload_enqueue_failure_is_503_and_leaves_profile_retryable(client, db: Session) -> None:
    """A broker outage must not strand the profile in ``extracting``.

    The resume is already stored and committed at that point, so the upload
    cannot be rolled back; ``extraction_failed`` is the status the re-extract
    endpoint and the UI retry action work from.
    """
    test_client, _ = client
    user = db.query(User).filter_by(email="api@example.com").one()

    def _broken_enqueue(resume_id: str, profile_id: str) -> None:
        raise RuntimeError("broker down")

    app.dependency_overrides[get_resume_service] = lambda: ResumeService(
        db,
        object_store=FakeStore(),
        bucket="test",
        max_size_bytes=1024 * 1024,
        enqueue_extraction=_broken_enqueue,
        user_id=user.id,
    )
    data = docx_with_text(["Jane Doe"])
    response = test_client.post("/api/v1/resumes", files={"file": ("cv.docx", data, DOCX_TYPE)})
    assert response.status_code == 503
    assert response.json()["detail"] == "Extraction queue unavailable"
    assert db.query(UserProfile).one().status.value == "extraction_failed"


def test_resume_ownership_returns_404_for_other_user(client, db: Session) -> None:
    """A resume id that exists but belongs to another user 404s, not 403 (no existence leak)."""
    test_client, _ = client
    resume_id = _upload(test_client)["resume"]["id"]

    _, other_token = create_user_with_session(db, email="other-resume@example.com")
    other_client = TestClient(app)
    other_client.cookies.set("ocb_session", other_token)

    assert other_client.get(f"/api/v1/resumes/{resume_id}").status_code == 404
    assert other_client.delete(f"/api/v1/resumes/{resume_id}").status_code == 404


def test_profile_ownership_returns_404_for_other_user(client, db: Session) -> None:
    """A profile id that exists but belongs to another user 404s on read and write."""
    test_client, _ = client
    profile_id = _upload(test_client)["profile"]["id"]

    _, other_token = create_user_with_session(db, email="other-profile@example.com")
    other_client = TestClient(app)
    other_client.cookies.set("ocb_session", other_token)

    assert other_client.get(f"/api/v1/profiles/{profile_id}").status_code == 404
    patch = other_client.patch(
        f"/api/v1/profiles/{profile_id}", json={"data": {"summary": "hijacked"}}
    )
    assert patch.status_code == 404
    assert other_client.delete(f"/api/v1/profiles/{profile_id}").status_code == 404
    assert test_client.get(f"/api/v1/profiles/{profile_id}").status_code == 200
