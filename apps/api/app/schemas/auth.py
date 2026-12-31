"""Request and response schemas for authentication endpoints."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, EmailStr, Field

from app.models.auth import UserRole
from app.models.documents import User


class RegisterRequest(BaseModel):
    """POST /auth/register request."""

    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    display_name: str | None = None


class LoginRequest(BaseModel):
    """POST /auth/login request.

    Password has no min_length: a too-short password must fail with the same
    401 as any other wrong password, not a 422 that leaks a validation rule
    meant for registration.
    """

    email: EmailStr
    password: str = Field(max_length=128)


class ChangePasswordRequest(BaseModel):
    """POST /auth/change-password request; the new password follows the registration rule."""

    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class MeResponse(BaseModel):
    """GET /auth/me response; also returned on register/login.

    Field set is fixed by spec: {id, email, display_name, role}.
    """

    id: uuid.UUID
    email: str
    display_name: str | None
    role: UserRole

    @classmethod
    def from_model(cls, user: User) -> MeResponse:
        """Convert a User model to a response."""
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
        )
