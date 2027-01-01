"""End-to-end: upload -> parse -> extract (fake LLM) -> manual edit.

Runs only inside the dev compose api container with
DOCUMENTS_INTEGRATION_TEST=1 (services reachable); skips cleanly elsewhere.

Unlike ``test_ingestion_e2e.py``, there is no throwaway-database fixture for
the documents feature: the upload endpoint is exercised through a real
``TestClient`` hitting the app's actual session factory and the real
documents S3 bucket (``settings.s3_bucket_documents``). ``_cleanup_after``
mirrors ``test_ingestion_e2e.py``'s cleanup style, adapted to delete straight
through the session factory and object store instead of a portal row, so
repeated runs do not leave a resume/profile/S3 object behind in the shared
dev environment.
"""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest


@contextmanager
def _authenticated_client(fastapi_app):
    """Create a real user + session row in the dev DB and an authenticated TestClient.

    This e2e test runs against the live dev database (see module docstring),
    so it needs an auth session backed by a real row, not a mocked dependency.
    The user is created and torn down within this context, mirroring how
    ``_cleanup_after`` owns the resume/profile/S3 object it creates.
    """
    import hashlib
    import secrets
    from datetime import timedelta

    from fastapi.testclient import TestClient
    from sqlalchemy import delete

    from app.db.session import get_session_factory
    from app.models._utils import _utcnow
    from app.models.auth import UserRole, UserSession
    from app.models.documents import User
    from app.services.auth.passwords import PasswordHasher

    session_factory = get_session_factory()

    with session_factory() as session:
        user = User(
            email=f"e2e-{secrets.token_hex(6)}@example.com",
            password_hash=PasswordHasher().hash(secrets.token_urlsafe(16)),
            role=UserRole.USER,
        )
        session.add(user)
        session.flush()
        user_id = user.id

        raw_token = secrets.token_urlsafe(32)
        session.add(
            UserSession(
                user_id=user_id,
                token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                expires_at=_utcnow() + timedelta(hours=1),
            )
        )
        session.commit()

    client = TestClient(fastapi_app)
    client.cookies.set("ocb_session", raw_token)

    try:
        yield client
    finally:
        with session_factory() as session:
            session.execute(delete(UserSession).where(UserSession.user_id == user_id))
            session.execute(delete(User).where(User.id == user_id))
            session.commit()


@contextmanager
def _cleanup_after(resume_id: str):
    """Delete the resume/profile rows and the S3 object this test creates.

    Runs in a ``finally`` so a test failure still leaves the dev database and
    documents bucket clean. Uses bulk ``DELETE`` statements rather than
    ``session.delete()`` on loaded ORM objects: the ``UserProfile.versions``
    relationship has no ``passive_deletes``/cascade configured, so an
    ORM-level cascade delete tries to null out ``profile_versions.profile_id``
    to de-associate the child rows instead of relying on the DB's own ``ON
    DELETE CASCADE``, which fails against that column's ``NOT NULL``
    constraint. Deleting child rows explicitly, in FK order, sidesteps that.
    """
    try:
        yield
    finally:
        import uuid

        from sqlalchemy import delete, select

        from app.core.config import settings
        from app.db.session import get_session_factory
        from app.models.documents import ProfileSource, ProfileVersion, Resume, UserProfile
        from app.services.object_storage import build_s3_client

        resume_uid = uuid.UUID(resume_id)
        session_factory = get_session_factory()
        storage_key: str | None = None
        with session_factory() as session:
            resume = session.get(Resume, resume_uid)
            if resume is not None:
                storage_key = resume.storage_key
            profile_ids = session.scalars(
                select(ProfileSource.profile_id).where(
                    ProfileSource.resume_id == resume_uid
                )
            ).all()
            if profile_ids:
                session.execute(
                    delete(ProfileVersion).where(
                        ProfileVersion.profile_id.in_(profile_ids)
                    )
                )
                session.execute(
                    delete(ProfileSource).where(
                        ProfileSource.profile_id.in_(profile_ids)
                    )
                )
                session.execute(
                    delete(UserProfile).where(UserProfile.id.in_(profile_ids))
                )
            if resume is not None:
                session.execute(delete(Resume).where(Resume.id == resume_uid))
            session.commit()

        if storage_key is not None:
            client = build_s3_client()
            try:
                client.delete_object(
                    Bucket=settings.s3_bucket_documents, Key=storage_key
                )
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass


@pytest.mark.usefixtures("integration_env_or_skip")
def test_resume_to_edited_profile_round_trip(monkeypatch) -> None:
    import sys

    sys.path.insert(0, "/packages/documents/tests")
    from fixtures import docx_with_text

    import app.workers.documents_tasks as tasks
    from app.main import app as fastapi_app
    from opencareerbazaar_documents import ProfileExtractionPipeline
    from opencareerbazaar_llm_gateway import DeterministicFakeCompletionClient

    reply = json.dumps({"summary": "Engineer", "skills": ["python"]})

    def fake_pipeline_factory():
        return ProfileExtractionPipeline(
            completion_client=DeterministicFakeCompletionClient(default_response=reply),
            completion_model="test-model",
        )

    # Run the extraction inline instead of via the broker.
    monkeypatch.setattr(
        tasks.extract_profile,
        "delay",
        lambda resume_id, profile_id: tasks.extract_profile_callable(
            resume_id=resume_id,
            profile_id=profile_id,
            pipeline_factory=fake_pipeline_factory,
        ),
    )

    with _authenticated_client(fastapi_app) as client:
        upload = client.post(
            "/api/v1/resumes",
            files={
                "file": (
                    "cv.docx",
                    docx_with_text(["Jane Doe", "Engineer at Acme"]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert upload.status_code == 201, upload.text
        resume_id = upload.json()["resume"]["id"]
        profile_id = upload.json()["profile"]["id"]

        with _cleanup_after(resume_id):
            profile = client.get(f"/api/v1/profiles/{profile_id}").json()
            assert profile["status"] == "ready"
            assert profile["data"]["summary"] == "Engineer"

            patched = client.patch(
                f"/api/v1/profiles/{profile_id}",
                json={"data": {**profile["data"], "summary": "Edited"}},
            )
            assert patched.status_code == 200
            assert patched.json()["version"] == profile["version"] + 1
