"""Portal-aware request header construction.

Shared by discovery (httpx GET on listing pages) and scraping
(per-listing detail fetch) so the bearer-token + user-agent + custom
header policy lives in exactly one place.
"""

from __future__ import annotations

import os

from opencareerbazaar_ingestion.config import PortalConfig


def build_request_headers(portal: PortalConfig) -> dict[str, str]:
    """Return the outgoing header set for ``portal``.

    Merges the portal's configured headers, sets a default User-Agent
    when configured, and resolves a ``bearer_env`` auth block by reading
    the named environment variable. Raises ``RuntimeError`` if the
    referenced env var is missing — refusing to fetch without the
    required credential.
    """

    headers = dict(portal.request.headers)
    if portal.request.user_agent:
        headers.setdefault("User-Agent", portal.request.user_agent)
    if portal.request.auth and portal.request.auth.type == "bearer_env":
        token = os.environ.get(portal.request.auth.token_env)
        if not token:
            raise RuntimeError(
                f"Portal {portal.id!r} requires env var {portal.request.auth.token_env}"
            )
        headers["Authorization"] = f"Bearer {token}"
    return headers
