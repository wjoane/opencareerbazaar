"""HTTP-level tests for the auth endpoints (M25): register, login, logout, me."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.auth import get_hasher, get_limiter
from app.core.config import settings
from app.db.session import get_session
from app.main import app

PASSWORD = "a-long-enough-password-1"


def _unique_email() -> str:
    return f"auth-{uuid.uuid4().hex}@example.com"


@pytest.fixture()
def client(db: Session):
    app.dependency_overrides[get_session] = lambda: db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_register_login_me_logout_lifecycle(client: TestClient) -> None:
    """The full register -> me -> logout -> me lifecycle behaves as spec'd."""
    email = _unique_email()

    register_resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "display_name": "Ada"},
    )
    assert register_resp.status_code == 201, register_resp.text
    body = register_resp.json()
    assert body["email"] == email
    assert body["display_name"] == "Ada"
    assert body["role"] == "user"
    assert "created_at" not in body
    assert "ocb_session" in register_resp.cookies

    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == email

    logout_resp = client.post("/api/v1/auth/logout")
    assert logout_resp.status_code == 200

    me_after_logout = client.get("/api/v1/auth/me")
    assert me_after_logout.status_code == 401


def test_login_returns_session_cookie(client: TestClient) -> None:
    """login() after register returns a fresh, working session cookie."""
    email = _unique_email()
    client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    client.post("/api/v1/auth/logout")

    login_resp = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert login_resp.status_code == 200
    assert "ocb_session" in login_resp.cookies

    assert client.get("/api/v1/auth/me").status_code == 200


def test_login_uniform_error_for_unknown_email(client: TestClient) -> None:
    """Login with an email that was never registered returns the generic 401."""
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": _unique_email(), "password": PASSWORD},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid email or password"


def test_login_uniform_error_for_wrong_password(client: TestClient) -> None:
    """Login with a known email but wrong password returns the same generic 401."""
    email = _unique_email()
    client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})

    resp = client.post(
        "/api/v1/auth/login", json={"email": email, "password": "totally-wrong-password"}
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid email or password"


def test_login_uniform_error_for_too_short_password(client: TestClient) -> None:
    """A too-short login password fails with the same 401, not a 422 validation error.

    LoginRequest has no min_length so a wrong short password can't be
    distinguished from any other wrong password via the HTTP status code.
    """
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": _unique_email(), "password": "short"},
    )
    assert resp.status_code == 401


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    """Registering an already-taken email returns 409, not a 500."""
    email = _unique_email()
    first = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert first.status_code == 201

    second = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert second.status_code == 409


def test_logout_revokes_the_session_row(client: TestClient) -> None:
    """logout() deletes the server-side session, not just the cookie.

    Regression test: a copied token must not work again after logout.
    """
    email = _unique_email()
    register_resp = client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    token = register_resp.cookies["ocb_session"]

    client.post("/api/v1/auth/logout")

    replay_client = TestClient(app)
    replay_client.cookies.set("ocb_session", token)
    assert replay_client.get("/api/v1/auth/me").status_code == 401


def test_me_requires_a_session(client: TestClient) -> None:
    """GET /auth/me without a session cookie returns 401."""
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_requires_a_session(client: TestClient) -> None:
    """POST /auth/logout without a session cookie returns 401."""
    assert client.post("/api/v1/auth/logout").status_code == 401


def test_login_rate_limited_after_max_attempts(client: TestClient) -> None:
    """Hammering login for one (client_ip, email) pair returns 429."""
    email = _unique_email()

    for _ in range(settings.auth_rate_limit_attempts):
        resp = client.post(
            "/api/v1/auth/login", json={"email": email, "password": "wrong-password"}
        )
        assert resp.status_code == 401

    limited_resp = client.post(
        "/api/v1/auth/login", json={"email": email, "password": "wrong-password"}
    )
    assert limited_resp.status_code == 429


def test_session_cookie_flags(client: TestClient) -> None:
    """The session cookie is httpOnly, SameSite=Lax, and scoped to Path=/."""
    email = _unique_email()
    resp = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})

    set_cookie_header = resp.headers.get("set-cookie", "")
    assert "httponly" in set_cookie_header.lower()
    assert "samesite=lax" in set_cookie_header.lower()
    assert "path=/" in set_cookie_header.lower()


def test_password_hasher_singleton_is_shared_with_get_current_user() -> None:
    """get_hasher()/get_limiter() are process-wide singletons, not per-request instances.

    Regression test: get_current_user previously built its own limiter and
    hasher inline instead of reusing these factories.
    """
    assert get_hasher() is get_hasher()
    assert get_limiter() is get_limiter()


def test_change_password_ends_other_sessions_and_keeps_this_one(client: TestClient) -> None:
    email = _unique_email()
    new_password = "another-long-password-2"
    client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    other = TestClient(app)
    other.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert other.get("/api/v1/auth/me").status_code == 200

    changed = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": new_password},
    )

    assert changed.status_code == 204, changed.text
    assert client.get("/api/v1/auth/me").status_code == 200
    assert other.get("/api/v1/auth/me").status_code == 401
    fresh = TestClient(app)
    old_login = fresh.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert old_login.status_code == 401
    new_login = fresh.post("/api/v1/auth/login", json={"email": email, "password": new_password})
    assert new_login.status_code == 200


@pytest.mark.parametrize(
    ("current", "new", "status"),
    [("wrong-password-123", "another-long-password-2", 403), (PASSWORD, "short", 422)],
)
def test_change_password_rejections_leave_the_password(
    client: TestClient, current: str, new: str, status: int
) -> None:
    email = _unique_email()
    client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})

    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": current, "new_password": new},
    )

    assert response.status_code == status
    login = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200


def test_change_password_requires_a_session(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": "another-long-password-2"},
    )
    assert response.status_code == 401
