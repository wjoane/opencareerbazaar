from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app
from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, UserProfile
from app.models.matching import (
    MatchFeedback,
    MatchScore,
    MatchScoreSource,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
)
from opencareerbazaar_deduplication import MatchReason

from _support import create_user_with_session

BASE = "/api/v1/profiles"


def _cluster(db: Session, title: str) -> JobCluster:
    cluster = JobCluster(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency_fill",
        fingerprint_loose="fp_" + uuid.uuid4().hex[:8],
        title=title,
        description_markdown="# Job",
        member_count=1,
    )
    db.add(cluster)
    db.commit()
    return cluster


def _score(
    db: Session,
    profile_id: uuid.UUID,
    cluster: JobCluster,
    *,
    score: str = "0.700",
    feedback: MatchFeedback | None = None,
    subscores: dict | None = None,
) -> None:
    db.add(
        MatchScore(
            profile_id=profile_id,
            cluster_id=cluster.id,
            score=Decimal(score),
            source=MatchScoreSource.LLM,
            feedback=feedback,
            subscores=subscores,
            scored_at=datetime.now(tz=timezone.utc),
        )
    )
    db.commit()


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
    client.cookies.set("ocb_session", token)
    response = client.put(
        f"{BASE}/{profile_id}/match-filter",
        json={"employment_type": ["not_a_real_type"]},
    )
    assert response.status_code == 422


def test_put_overlapping_skills_returns_422(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "skills@example.com")
    client.cookies.set("ocb_session", token)
    response = client.put(
        f"{BASE}/{profile_id}/match-filter",
        json={"skills": ["python"], "skills_exclude": ["Python"]},
    )
    assert response.status_code == 422


def test_put_then_get_roundtrip(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "roundtrip@example.com")
    client.cookies.set("ocb_session", token)

    put = client.put(
        f"{BASE}/{profile_id}/match-filter", json={"seniority": ["senior"]}
    )
    assert put.status_code == 200, put.text
    assert put.json()["filters"]["seniority"] == ["senior"]
    assert put.json()["profile_id"] == profile_id

    got = client.get(f"{BASE}/{profile_id}/match-filter")
    assert got.status_code == 200
    assert got.json()["filters"]["seniority"] == ["senior"]


def test_put_on_finalized_profile_makes_jobs_pending_right_away(
    client, db: Session, monkeypatch
) -> None:
    """The user sees waiting work even while no worker is running."""
    published: list[uuid.UUID] = []
    monkeypatch.setattr("app.routers.matching.enqueue_score_match", published.append)
    profile_id, token = _owned_profile(db, "pending@example.com")
    db.get(UserProfile, uuid.UUID(profile_id)).status = ProfileStatus.FINALIZED
    _cluster(db, "Backend Engineer")
    db.commit()
    client.cookies.set("ocb_session", token)

    assert client.put(f"{BASE}/{profile_id}/match-filter", json={}).status_code == 200

    assert len(published) == 1
    assert client.get(f"{BASE}/{profile_id}/matches/stats").json()["pending"] == 1


def test_second_put_replaces_no_duplicate(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "replace@example.com")
    client.cookies.set("ocb_session", token)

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
    client.cookies.set("ocb_session", token)
    assert client.get(f"{BASE}/{profile_id}/match-filter").status_code == 404


def test_cross_user_access_returns_404(client, db: Session) -> None:
    profile_id, owner_token = _owned_profile(db, "owner@example.com")
    client.cookies.set("ocb_session", owner_token)
    client.put(f"{BASE}/{profile_id}/match-filter", json={"seniority": ["senior"]})

    _, other_token = create_user_with_session(db, email="other@example.com")
    other = TestClient(app)
    other.cookies.set("ocb_session", other_token)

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
    client.cookies.set("ocb_session", token)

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
    client.cookies.set("ocb_session", token)
    client.put(f"{BASE}/{profile_id}/match-filter", json={"seniority": ["lead"]})

    assert client.delete(f"{BASE}/{profile_id}/match-filter").status_code == 204
    assert client.get(f"{BASE}/{profile_id}/match-filter").status_code == 404


def test_list_matches_returns_threshold_and_excludes_dismissed(
    client, db: Session
) -> None:
    profile_id, token = _owned_profile(db, "matches@example.com")
    client.cookies.set("ocb_session", token)
    pid = uuid.UUID(profile_id)
    kept = _cluster(db, "Kept")
    dismissed = _cluster(db, "Dismissed")
    _score(db, pid, kept, score="0.800")
    _score(db, pid, dismissed, score="0.900", feedback=MatchFeedback.DISMISSED)

    response = client.get(f"{BASE}/{profile_id}/matches")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["threshold"] == 0.60
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [str(kept.id)]
    assert body["items"][0]["score"] == "0.800"

    with_dismissed = client.get(
        f"{BASE}/{profile_id}/matches", params={"include_dismissed": "true"}
    ).json()
    assert with_dismissed["total"] == 2


def test_list_matches_foreign_profile_returns_404(client, db: Session) -> None:
    profile_id, _ = _owned_profile(db, "matchowner@example.com")
    _, other_token = create_user_with_session(db, email="matchother@example.com")
    other = TestClient(app)
    other.cookies.set("ocb_session", other_token)

    assert other.get(f"{BASE}/{profile_id}/matches").status_code == 404
    assert other.get(f"{BASE}/{profile_id}/matches/stats").status_code == 404


def test_list_matches_invalid_stored_filter_returns_422(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "drift@example.com")
    client.cookies.set("ocb_session", token)
    db.add(
        ProfileMatchFilter(
            profile_id=uuid.UUID(profile_id),
            filters={"seniority": ["no_such_level"]},
        )
    )
    db.commit()

    assert client.get(f"{BASE}/{profile_id}/matches").status_code == 422


def test_list_matches_limit_over_100_returns_422(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "limit@example.com")
    client.cookies.set("ocb_session", token)
    assert (
        client.get(f"{BASE}/{profile_id}/matches", params={"limit": 200}).status_code
        == 422
    )


def test_matches_stats_reports_counts(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "stats@example.com")
    client.cookies.set("ocb_session", token)
    pid = uuid.UUID(profile_id)
    _score(db, pid, _cluster(db, "A"))
    db.add(
        MatchScoringJob(
            profile_id=pid,
            cluster_id=_cluster(db, "B").id,
            status=MatchScoringJobStatus.QUEUED.value,
        )
    )
    db.commit()

    stats = client.get(f"{BASE}/{profile_id}/matches/stats")
    assert stats.status_code == 200, stats.text
    body = stats.json()
    assert body["scored"] == 1
    assert body["pending"] == 1
    assert body["failed"] == 0
    assert body["by_source"] == {"llm": 1}


def _feedback_url(profile_id: str, cluster: JobCluster) -> str:
    return f"{BASE}/{profile_id}/matches/{cluster.id}/feedback"


def test_feedback_set_then_clear_round_trip(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "fb-roundtrip@example.com")
    client.cookies.set("ocb_session", token)
    cluster = _cluster(db, "Match")
    _score(db, uuid.UUID(profile_id), cluster, score="0.900", subscores={"skills": 0.9})

    down = client.post(_feedback_url(profile_id, cluster), json={"feedback": "down"})
    assert down.status_code == 200, down.text
    body = down.json()
    assert body["feedback"] == "down"
    assert body["source"] == "feedback"
    assert body["score"] == "0.000"
    assert body["feedback_at"] is not None

    cleared = client.post(_feedback_url(profile_id, cluster), json={"feedback": None})
    assert cleared.status_code == 200, cleared.text
    cleared_body = cleared.json()
    assert cleared_body["feedback"] is None
    assert cleared_body["source"] == "llm"
    assert cleared_body["score"] == "0.900"


def test_feedback_clear_without_subscores_returns_409(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "fb-409@example.com")
    client.cookies.set("ocb_session", token)
    cluster = _cluster(db, "NoSub")
    _score(
        db,
        uuid.UUID(profile_id),
        cluster,
        feedback=MatchFeedback.DOWN,
        subscores=None,
    )

    resp = client.post(_feedback_url(profile_id, cluster), json={"feedback": None})
    assert resp.status_code == 409, resp.text


def test_feedback_missing_score_returns_404(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "fb-404@example.com")
    client.cookies.set("ocb_session", token)
    cluster = _cluster(db, "Unscored")

    resp = client.post(_feedback_url(profile_id, cluster), json={"feedback": "up"})
    assert resp.status_code == 404, resp.text


def test_feedback_foreign_profile_returns_404(client, db: Session) -> None:
    profile_id, _ = _owned_profile(db, "fb-owner@example.com")
    cluster = _cluster(db, "Owned")
    _score(db, uuid.UUID(profile_id), cluster)

    _, other_token = create_user_with_session(db, email="fb-other@example.com")
    other = TestClient(app)
    other.cookies.set("ocb_session", other_token)

    resp = other.post(_feedback_url(profile_id, cluster), json={"feedback": "up"})
    assert resp.status_code == 404, resp.text


def test_feedback_set_is_idempotent(client, db: Session) -> None:
    profile_id, token = _owned_profile(db, "fb-idem@example.com")
    client.cookies.set("ocb_session", token)
    cluster = _cluster(db, "Idem")
    _score(db, uuid.UUID(profile_id), cluster, subscores={"skills": 0.5})

    first = client.post(_feedback_url(profile_id, cluster), json={"feedback": "up"})
    second = client.post(_feedback_url(profile_id, cluster), json={"feedback": "up"})
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["feedback_at"] == first.json()["feedback_at"]
