"""Cookie management and authentication dependencies for FastAPI.

Provides session cookie helpers and FastAPI dependencies for extracting
and enforcing authentication state.
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import InMemoryFixedWindowLimiter, LoginRateLimiter
from app.db.session import get_session
from app.models.auth import UserRole
from app.models.documents import User
from app.services.auth.passwords import PasswordHasher
from app.services.auth.service import AuthService


@lru_cache(maxsize=1)
def get_limiter() -> LoginRateLimiter:
    """Get the process-wide singleton rate limiter."""
    return InMemoryFixedWindowLimiter(
        max_attempts=settings.auth_rate_limit_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )


@lru_cache(maxsize=1)
def get_hasher() -> PasswordHasher:
    """Get the process-wide singleton password hasher."""
    return PasswordHasher()


def _cookie_secure() -> bool:
    """Whether the session cookie should be marked Secure (non-dev environments)."""
    return settings.app_env != "development"


def set_session_cookie(response: Response, token: str) -> None:
    """Set the session cookie on a response.

    Args:
        response: FastAPI Response object to set cookie on.
        token: Raw session token (will be stored in cookie as-is).
    """
    max_age = settings.session_ttl_days * 86400
    response.set_cookie(
        key="jfe_session",
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_cookie_secure(),
    )


def clear_session_cookie(response: Response) -> None:
    """Clear the session cookie from a response.

    Args:
        response: FastAPI Response object to clear cookie from.
    """
    response.delete_cookie(key="jfe_session", path="/", secure=_cookie_secure())


def get_current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> User:
    """Dependency to extract and validate the current user from session cookie.

    Reads the jfe_session cookie, resolves it via AuthService, and returns the
    user. Raises 401 Unauthorized if the cookie is missing or invalid.

    Args:
        request: FastAPI Request object.
        session: Database session.

    Returns:
        User object from the session.

    Raises:
        HTTPException: 401 if cookie missing or invalid.
    """
    token = request.cookies.get("jfe_session")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    auth_service = AuthService(session, get_limiter(), get_hasher())

    user = auth_service.resolve_session(token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired session")

    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Dependency to enforce admin role.

    Checks that the user has admin role. Raises 403 Forbidden if not.

    Args:
        user: User from get_current_user dependency.

    Returns:
        User object if admin, raises otherwise.

    Raises:
        HTTPException: 403 if user is not admin.
    """
    if user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user
