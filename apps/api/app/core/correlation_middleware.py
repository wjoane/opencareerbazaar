"""Set a per-request correlation id (header or generated) for the duration of the request."""

from __future__ import annotations

import re
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from opencareerbazaar_shared.logging import clear_correlation_id, set_correlation_id

_HEADER = "X-Correlation-ID"

# Inbound IDs must be safe alphanumeric tokens; reject oversized or
# special-character values to prevent header bloat and log injection.
_SAFE_CID = re.compile(r"^[A-Za-z0-9._\-]{1,128}$")


def _validate_cid(raw: str | None) -> str:
    if raw is not None and _SAFE_CID.match(raw):
        return raw
    return uuid.uuid4().hex[:8]


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        raw = request.headers.get(_HEADER) or request.headers.get("X-Request-ID")
        cid = _validate_cid(raw)
        token = set_correlation_id(cid)
        try:
            response = await call_next(request)
            response.headers[_HEADER] = cid
            return response
        finally:
            clear_correlation_id(token)
