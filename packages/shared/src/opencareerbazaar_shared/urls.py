"""URL resolution and canonicalization for discovered listings."""

from __future__ import annotations

from urllib.parse import (
    parse_qsl,
    urldefrag,
    urlencode,
    urljoin,
    urlsplit,
    urlunsplit,
)

TRACKING_PARAM_PREFIXES: tuple[str, ...] = ("utm_", "mc_")
TRACKING_PARAM_NAMES: frozenset[str] = frozenset(
    {
        "gclid",
        "fbclid",
        "_ga",
        "ref",
        "ref_src",
        "ref_url",
        "source",
        "campaign",
        "trk",
    }
)


def _is_tracking_param(name: str) -> bool:
    lower = name.lower()
    if lower in TRACKING_PARAM_NAMES:
        return True
    return any(lower.startswith(prefix) for prefix in TRACKING_PARAM_PREFIXES)


def resolve_url(listing_url: str, *, source_page_url: str | None, base_url: str) -> str:
    """Resolve a possibly-relative ``listing_url`` against the page or base URL."""

    base = source_page_url or base_url
    return urljoin(base, listing_url)


def canonicalize_url(
    listing_url: str,
    *,
    source_page_url: str | None = None,
    base_url: str = "",
) -> str:
    """Return a stable canonical form of ``listing_url`` for deduplication.

    The transform: resolve relative -> drop fragment -> lowercase scheme/host
    -> drop default port -> strip tracking params -> sort remaining params
    -> trim trailing slash on non-root paths.
    """

    resolved = resolve_url(listing_url, source_page_url=source_page_url, base_url=base_url)
    defragged, _ = urldefrag(resolved)
    parts = urlsplit(defragged)

    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()

    netloc = host
    if parts.port is not None:
        default_port = {"http": 80, "https": 443}.get(scheme)
        if parts.port != default_port:
            netloc = f"{host}:{parts.port}"
    if parts.username:
        userinfo = parts.username
        if parts.password:
            userinfo = f"{userinfo}:{parts.password}"
        netloc = f"{userinfo}@{netloc}"

    path = parts.path
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    if path == "":
        path = "/"

    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(k)
    ]
    kept.sort(key=lambda kv: (kv[0], kv[1]))
    query = urlencode(kept, doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))
