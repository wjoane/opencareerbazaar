"""Internal utilities for sanitizing error strings before persistence.

Prevents accidental storage of presigned S3 URLs, API key query params, or
similar credentials that may surface in driver-level error messages.

Sensitive-parameter policy: a query parameter is redacted when its name
(case-insensitive) matches any of:
  key, token, secret, password, credential, auth, signature

"key" is intentionally broad — query params named "key" are almost always
API keys in practice (e.g. ?key=<google-api-key>). Non-secret count/id/type
params use different names in every major API we integrate with. If a future
portal uses "key" for a non-sensitive value, the over-redaction only affects
diagnostic text, not correctness.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

# Excludes common trailing delimiters (parens, quotes, angle brackets) that
# appear in prose error messages where a URL is embedded in surrounding text.
_URL_RE = re.compile(r"""https?://[^\s'"<>()\[\]]+""")
_SENSITIVE_PARAM_RE = re.compile(
    r"key|token|secret|password|credential|auth|signature",
    re.IGNORECASE,
)


def _sanitize_error(error: str) -> str:
    """Redact auth/credential query parameters from any URLs in *error*."""
    return _URL_RE.sub(_redact_url_match, error)


def _redact_url_match(m: re.Match[str]) -> str:
    url = m.group(0)
    try:
        parsed = urlparse(url)
        if not parsed.query:
            return url
        params = parse_qs(parsed.query, keep_blank_values=True)
        cleaned = {
            k: ["REDACTED"] if _SENSITIVE_PARAM_RE.search(k) else v
            for k, v in params.items()
        }
        return urlunparse(parsed._replace(query=urlencode(cleaned, doseq=True)))
    except Exception:  # noqa: BLE001
        return url
