"""URL normalization transformer.

Delegates to ``opencareerbazaar_shared.urls`` canonicalisation so listing URLs
we store match the ones already in ``source_listing_refs.canonical_url``.

Returns ``None`` for malformed input (missing scheme/netloc, or any
scheme other than http/https). The pipeline's validation pass records
this as an extraction error so the original raw value remains
traceable in ``extraction_metadata`` even though the normalized column
ends up NULL.
"""

from __future__ import annotations

from urllib.parse import urlparse

from opencareerbazaar_shared.logging import get_logger
from opencareerbazaar_shared.urls import canonicalize_url

_log = get_logger("normalization")


def normalize_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        _log.trace("url rejected", input=value)
        return None
    result = canonicalize_url(value)
    _log.trace("url normalized", input=value, output=result)
    return result
