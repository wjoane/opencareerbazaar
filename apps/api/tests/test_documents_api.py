from __future__ import annotations

import sys
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app
from app.models.documents import Resume, User
from app.routers.profiles import get_profile_service
from app.routers.resumes import get_resume_service
from app.services.documents import ProfileService, ResumeService

sys.path.insert(0, "/packages/documents/tests")
from fixtures import docx_with_text  # noqa: E402

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class FakeStore:
    def put_object(self, *, Bucket, Key, Body, ContentType):
        return None


@pytest.fixture()
def client(db: Session):
    user = User(email="api@example.com")
    db.add(user)
    db.commit()
    enqueued: list[tuple[str, str]] = []

    def _resume_service():
        return ResumeService(
            db, object_store=FakeStore(), bucket="test", max_size_bytes=1024 * 1024,
            enqueue_extraction=lambda r, p: enqueued.append((r, p)), user_id=user.id,
        )

    def _profile_service():
        return ProfileService(
            db, enqueue_extraction=lambda r, p: enqueued.append((r, p)), user_id=user.id
        )

    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_resume_service] = _resume_service
    app.dependency_overrides[get_profile_service] = _profile_service
    try:
        yield TestClient(app), enqueued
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
    response = test_client.post(
        "/api/v1/resumes", files={"file": ("cv.txt", b"hi", "text/plain")}
    )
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


class UploadNeverReachedService(ResumeService):
    def upload(self, *, filename, content_type, data, profile_id=None):
        raise AssertionError("upload must not be reached when the declared size is oversized")


def test_upload_declared_size_precheck_rejects(client, db: Session) -> None:
    test_client, _ = client
    user = db.query(User).filter_by(email="api@example.com").one()
    app.dependency_overrides[get_resume_service] = lambda: UploadNeverReachedService(
        db, object_store=FakeStore(), bucket="test", max_size_bytes=1024,
        enqueue_extraction=lambda r, p: None, user_id=user.id,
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


def test_upload_storage_failure_is_503_without_committed_rows(
    client, db: Session
) -> None:
    test_client, _ = client
    user = db.query(User).filter_by(email="api@example.com").one()
    app.dependency_overrides[get_resume_service] = lambda: ResumeService(
        db, object_store=FailingStore(), bucket="test", max_size_bytes=1024 * 1024,
        enqueue_extraction=lambda r, p: None, user_id=user.id,
    )
    data = docx_with_text(["Jane Doe"])
    response = test_client.post(
        "/api/v1/resumes", files={"file": ("cv.docx", data, DOCX_TYPE)}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "Document storage unavailable"
    assert db.query(Resume).count() == 0
