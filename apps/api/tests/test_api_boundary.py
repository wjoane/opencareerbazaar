"""Boundary sweep: every /api/v1 route requires a session; admin routes
require the admin role (M25).

Walks the app's OpenAPI schema instead of a hardcoded route list, so a route
added to an already-gated router is covered automatically, and a route added
to a router that forgets `Depends(get_current_user)` fails this test instead
of shipping unprotected. See spec docs/specs/M25-user-auth.md §11
("Boundary sweep").
"""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app

from _support import create_authenticated_client

# Public per spec §6.2: everything else under /api/v1 requires a session.
PUBLIC_ROUTES = {
    ("post", "/api/v1/auth/register"),
    ("post", "/api/v1/auth/login"),
}

ADMIN_PREFIX = "/api/v1/admin/"

_PATH_PARAM_RE = re.compile(r"{\w+}")


def _fill_path_params(path: str) -> str:
    """Replace `{param}` placeholders with a dummy UUID.

    The auth dependency runs before the route looks up the resource, so a
    nonexistent id still exercises the 401/403 we're asserting on.
    """
    return _PATH_PARAM_RE.sub(lambda _match: str(uuid.uuid4()), path)


def _all_v1_routes() -> list[tuple[str, str]]:
    spec = app.openapi()
    return [
        (method, path)
        for path, methods in spec["paths"].items()
        if path.startswith("/api/v1")
        for method in methods
    ]


@pytest.fixture()
def anon_client(db: Session):
    app.dependency_overrides[get_session] = lambda: db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("method,path", _all_v1_routes())
def test_route_requires_session_when_unauthenticated(
    anon_client: TestClient, method: str, path: str
) -> None:
    """Every /api/v1 route except register/login returns 401 with no session cookie."""
    if (method, path) in PUBLIC_ROUTES:
        pytest.skip("public route")

    response = anon_client.request(method.upper(), _fill_path_params(path))

    assert response.status_code == 401, (
        f"{method.upper()} {path} should require a session, got {response.status_code}"
    )


@pytest.mark.parametrize(
    "method,path",
    [(m, p) for m, p in _all_v1_routes() if p.startswith(ADMIN_PREFIX)],
)
def test_admin_route_rejects_non_admin_session(db: Session, method: str, path: str) -> None:
    """Every /api/v1/admin/* route returns 403 for an authenticated non-admin user."""
    client = create_authenticated_client(db, email=f"boundary-{uuid.uuid4().hex}@example.com")
    try:
        response = client.request(method.upper(), _fill_path_params(path))
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403, (
        f"{method.upper()} {path} should reject a non-admin session, got {response.status_code}"
    )


def test_boundary_sweep_covers_every_registered_router() -> None:
    """Sanity check that the sweep isn't accidentally empty (e.g. app failed to build)."""
    routes = _all_v1_routes()
    assert len(routes) >= 10
    assert any(path.startswith(ADMIN_PREFIX) for _method, path in routes)
