from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app
from app.models.documents import ProfileStatus, UserProfile
from app.models.matching import ProfileMatchFilter

from _support import create_user_with_session

BASE = "/api/v1/profiles"


@pytest.fixture()
def client(db: Session):
    """Authenticated client wired to the test session.

    Only ``get_session`` is overridden; the real ``get_current_user`` and
    ``MatchFilterService`` run, so two cookies genuinely exercise per-user
    ownership scoping.
    """
    app.dependency_overrides[get_session] = lambda: db
    try:
        test_client = TestClient(app)
        yield test_client
    finally:
        app.dependency_overrides.clear()


def _owned_profile(db: Session, email: str) -> tuple[str, str]:
    """Create a user + session and an owned profile; return (profile_id, token)."""
    user, token = create_user_with_session(db, email=email)
    profile = UserProfile(user_id=user.id, name="Main", status=ProfileStatus.READY)
    db.add(profile)
    db.commit()
    return str(profile.id), token


def test_put_invalid_enum_returns_422(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "enum@example.com")
    client.cookies.set("jfe_session", token)
    response = client.put(
        f"{BASE}/{profile_id}/match-filter",
        json={"employment_type": ["not_a_real_type"]},
    )
    assert response.status_code == 422


def test_put_overlapping_skills_returns_422(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "skills@example.com")
    client.cookies.set("jfe_session", token)
    response = client.put(
        f"{BASE}/{profile_id}/match-filter",
        json={"skills": ["python"], "skills_exclude": ["Python"]},
    )
    assert response.status_code == 422


def test_put_then_get_roundtrip(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "roundtrip@example.com")
    client.cookies.set("jfe_session", token)

    put = client.put(
        f"{BASE}/{profile_id}/match-filter", json={"seniority": ["senior"]}
    )
    assert put.status_code == 200, put.text
    assert put.json()["filters"]["seniority"] == ["senior"]
    assert put.json()["profile_id"] == profile_id

    got = client.get(f"{BASE}/{profile_id}/match-filter")
    assert got.status_code == 200
    assert got.json()["filters"]["seniority"] == ["senior"]


def test_second_put_replaces_no_duplicate(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "replace@example.com")
    client.cookies.set("jfe_session", token)

    client.put(f"{BASE}/{profile_id}/match-filter", json={"seniority": ["junior"]})
    put2 = client.put(
        f"{BASE}/{profile_id}/match-filter",
        json={"employment_type": ["contract"]},
    )
    assert put2.status_code == 200

    rows = (
        db.query(ProfileMatchFilter)
        .filter_by(profile_id=uuid.UUID(profile_id))
        .all()
    )
    assert len(rows) == 1
    got = client.get(f"{BASE}/{profile_id}/match-filter").json()
    assert got["filters"].get("seniority") is None
    assert got["filters"]["employment_type"] == ["contract"]


def test_get_missing_filter_returns_404(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "missing@example.com")
    client.cookies.set("jfe_session", token)
    assert client.get(f"{BASE}/{profile_id}/match-filter").status_code == 404


def test_cross_user_access_returns_404(client, db: Session) -> None:
    profile_id, owner_token = _owned_profile(db, "owner@example.com")
    client.cookies.set("jfe_session", owner_token)
    client.put(f"{BASE}/{profile_id}/match-filter", json={"seniority": ["senior"]})

    _, other_token = create_user_with_session(db, email="other@example.com")
    other = TestClient(app)
    other.cookies.set("jfe_session", other_token)

    assert other.get(f"{BASE}/{profile_id}/match-filter").status_code == 404
    assert (
        other.put(
            f"{BASE}/{profile_id}/match-filter", json={"seniority": ["mid"]}
        ).status_code
        == 404
    )
    assert other.delete(f"{BASE}/{profile_id}/match-filter").status_code == 404


def test_put_then_get_language_filter_roundtrip(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "lang@example.com")
    client.cookies.set("jfe_session", token)

    put = client.put(
        f"{BASE}/{profile_id}/match-filter",
        json={
            "languages": [
                {"language_iso639_1": "DE", "level": "b2"},
                {"language_iso639_1": "en"},
            ]
        },
    )
    assert put.status_code == 200, put.text

    row = (
        db.query(ProfileMatchFilter)
        .filter_by(profile_id=uuid.UUID(profile_id))
        .one()
    )
    assert row.filters["languages"] == [
        {"language_iso639_1": "de", "level": "b2"},
        {"language_iso639_1": "en"},
    ]

    got = client.get(f"{BASE}/{profile_id}/match-filter").json()
    assert got["filters"]["languages"] == [
        {"language_iso639_1": "de", "level": "b2"},
        {"language_iso639_1": "en", "level": None},
    ]


def test_delete_returns_204_then_get_404(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "delete@example.com")
    client.cookies.set("jfe_session", token)
    client.put(f"{BASE}/{profile_id}/match-filter", json={"seniority": ["lead"]})

    assert client.delete(f"{BASE}/{profile_id}/match-filter").status_code == 204
    assert client.get(f"{BASE}/{profile_id}/match-filter").status_code == 404
