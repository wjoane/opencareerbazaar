"""Shared-secret guard for the admin API.

Prototype-stage access control (M24): one ``ADMIN_API_TOKEN`` env secret,
presented as an ``X-Admin-Token`` header and compared in constant time.
Replace with real user auth + admin role when the API grows accounts.
"""

from __future__ import annotations

import secrets

from fastapi import Header, HTTPException

from app.core.config import settings


def require_admin_token(x_admin_token: str | None = Header(default=None)) -> None:
    if not settings.admin_api_token:
        raise HTTPException(status_code=503, detail="Admin API not configured")
    if x_admin_token is None or not secrets.compare_digest(
        x_admin_token, settings.admin_api_token
    ):
        raise HTTPException(status_code=401, detail="Invalid admin token")
