"""Authentication API endpoints: register, login, change-password, logout, me.

All endpoints are public in Step 3. Gating happens in Step 5.
Rate limiting is applied to register, login and change-password: 10 attempts
per (client IP, email) per 60 seconds → 429.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.auth import (
    clear_session_cookie,
    get_current_user,
    get_hasher,
    get_limiter,
    set_session_cookie,
)
from app.db.session import get_session
from app.models.documents import User
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MeResponse,
    RegisterRequest,
)
from app.services.auth.service import (
    AuthService,
    InvalidCredentials,
    RateLimited,
    UserAlreadyExists,
)
from opencareerbazaar_shared.logging import get_logger

router = APIRouter()
log = get_logger("api", "general")


def _get_auth_service(session: Session = Depends(get_session)) -> AuthService:
    """Dependency to create an AuthService instance."""
    return AuthService(session, get_limiter(), get_hasher())


@router.post("/register", status_code=201)
async def register(
    request_data: RegisterRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> MeResponse:
    """Register a new user and auto-login.

    Args:
        request_data: Registration request (email, password, display_name).
        request: FastAPI request for client IP.
        response: FastAPI response, used to set the session cookie.
        session: Database session.

    Returns:
        MeResponse with user details.

    Raises:
        HTTPException: 409 if email already exists, 429 if rate-limited.
    """
    client_ip = request.client.host if request.client else "unknown"
    auth_service = _get_auth_service(session)

    try:
        user, raw_token = auth_service.register(
            email=request_data.email,
            password=request_data.password,
            client_ip=client_ip,
            display_name=request_data.display_name,
        )
    except RateLimited:
        log.warn("register rate limited")
        raise HTTPException(status_code=429, detail="Too many attempts")
    except UserAlreadyExists:
        raise HTTPException(
            status_code=409,
            detail="Email already registered",
        )

    log.info("user registered", user_id=str(user.id))

    set_session_cookie(response, raw_token)
    return MeResponse.from_model(user)


@router.post("/login")
async def login(
    request_data: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> MeResponse:
    """Log in a user.

    Args:
        request_data: Login request (email, password).
        request: FastAPI request for client IP.
        response: FastAPI response, used to set the session cookie.
        session: Database session.

    Returns:
        MeResponse with user details.

    Raises:
        HTTPException: 401 on invalid credentials, 429 if rate-limited.
    """
    client_ip = request.client.host if request.client else "unknown"
    auth_service = _get_auth_service(session)

    try:
        user, raw_token = auth_service.login(
            email=request_data.email,
            password=request_data.password,
            client_ip=client_ip,
        )
    except RateLimited:
        log.warn("login rate limited")
        raise HTTPException(status_code=429, detail="Too many attempts")
    except InvalidCredentials:
        log.info("login failed")
        raise HTTPException(
            status_code=401,
            detail="invalid email or password",
        )

    log.info("login success", user_id=str(user.id))

    set_session_cookie(response, raw_token)
    return MeResponse.from_model(user)


@router.post("/change-password", status_code=204)
async def change_password(
    request_data: ChangePasswordRequest,
    request: Request,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> None:
    """Change the signed-in user's password and end their other sessions.

    Raises:
        HTTPException: 401 if not authenticated, 403 if the current password is
            wrong (401 would read as an expired session), 429 if rate-limited.
    """
    try:
        _get_auth_service(session).change_password(
            user,
            current_password=request_data.current_password,
            new_password=request_data.new_password,
            client_ip=request.client.host if request.client else "unknown",
            raw_token=request.cookies["ocb_session"],
        )
    except RateLimited as err:
        log.warn("change password rate limited")
        raise HTTPException(status_code=429, detail="Too many attempts") from err
    except InvalidCredentials as err:
        raise HTTPException(
            status_code=403, detail="Current password is incorrect"
        ) from err
    log.info("password changed", user_id=str(user.id))


@router.post("/logout")
async def logout(
    request: Request,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Response:
    """Log out the current user.

    Deletes the server-side session row (not just the cookie), so a copied
    or stolen token cannot be replayed after logout.

    Args:
        request: FastAPI request object.
        session: Database session.
        user: Current user from dependency.

    Returns:
        Empty JSON object.

    Raises:
        HTTPException: 401 if not authenticated.
    """
    token = request.cookies.get("ocb_session")
    if token:
        AuthService(session, get_limiter(), get_hasher()).logout(token)

    response = Response(content='{}', media_type="application/json")
    clear_session_cookie(response)
    return response


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)) -> MeResponse:
    """Get the current user's details.

    Args:
        user: Current user from dependency.

    Returns:
        MeResponse with user details.

    Raises:
        HTTPException: 401 if not authenticated.
    """
    return MeResponse.from_model(user)
