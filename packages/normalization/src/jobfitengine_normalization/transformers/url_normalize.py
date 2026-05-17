"""URL normalization transformer.

Delegates to the ingestion package's canonicalisation so listing URLs we
store match the ones already in ``source_listing_refs.canonical_url``.

Returns ``None`` for malformed input (missing scheme/netloc, or any
scheme other than http/https). The pipeline's validation pass records
this as an extraction error so the original raw value remains
traceable in ``extraction_metadata`` even though the normalized column
ends up NULL.
"""

from __future__ import annotations

from urllib.parse import urlparse

from jobfitengine_ingestion.urls import canonicalize_url


def normalize_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return canonicalize_url(value)
