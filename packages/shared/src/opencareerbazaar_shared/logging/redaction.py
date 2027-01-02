"""Key-based and pattern-based redaction so secrets never reach a log line."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_SENSITIVE: frozenset[str] = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "authorization",
        "auth",
        "credential",
        "credentials",
        "private_key",
        "cookie",
        "session",
        "ssn",
    }
)

# Splits compound key names on _ / - / . boundaries.
_SEP = re.compile(r"[_\-\.]+")

_MASK = "***"

# = separator: broad identifier match + _is_sensitive() callback.
# Using a broad key pattern is safe here because bare "=" in English prose is
# rare; the callback skips non-sensitive words (e.g. count=10).
# Handles: compound/underscore keys (s3_secret_access_key=), hyphenated keys
# (api-key=, private-key=), and spaced separators (password = hunter2).
_KV_EQUALS_PATTERN = re.compile(
    r"(?<![a-zA-Z0-9])([a-zA-Z][a-zA-Z0-9_\-\.]*)(\s*=\s*)([^\s&\"'<>]+)",
    re.IGNORECASE,
)

# : separator (exact words): only sensitive keywords, avoiding greedy prose
# matches like "failed: password:hunter2" → key=failed, value=password:hunter2.
# Handles "password:hunter2" and "password: hunter2".
_KV_COLON_PATTERN = re.compile(
    r"(?<![a-zA-Z0-9_])("
    + "|".join(re.escape(s) for s in sorted(_SENSITIVE, key=len, reverse=True))
    + r")(\s*:\s*)([^\s&\"'<>]+)",
    re.IGNORECASE,
)

# : separator (compound keys): broad match restricted to identifiers that
# contain at least one _ / - / . separator. Simple prose words (failed,
# error, password) never match, so there is no greedy consumption risk.
# Handles "s3_secret_access_key: AKIA...", "api-key: s3cr3t", etc.
_KV_COLON_COMPOUND_PATTERN = re.compile(
    r"(?<![a-zA-Z0-9])([a-zA-Z][a-zA-Z0-9]*(?:[_\-\.][a-zA-Z0-9]+)+)(\s*:\s*)([^\s&\"'<>]+)",
    re.IGNORECASE,
)

_BEARER_PATTERN = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)


def _is_sensitive(key: object) -> bool:
    lower = str(key).lower()
    if lower in _SENSITIVE:
        return True
    # Cross-separator normalisation: api-key → api_key, refresh-token → refresh_token.
    normalized = _SEP.sub("_", lower).strip("_")
    if normalized in _SENSITIVE:
        return True
    return any(seg in _SENSITIVE for seg in _SEP.split(lower))


def _kv_sub(m: re.Match[str]) -> str:
    if _is_sensitive(m.group(1)):
        return m.group(1) + m.group(2) + _MASK
    return m.group(0)


def _redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return redact(value)
    if isinstance(value, (list, tuple)):
        return type(value)(_redact_value(item) for item in value)
    if isinstance(value, str):
        return sanitize_text(value)
    return value


def redact(context: Mapping[Any, Any]) -> dict[Any, Any]:
    """Return a copy with sensitive data removed.

    - Keys matching ``_SENSITIVE`` (exact, cross-separator normalised, or
      word-boundary compound) have their value replaced with ``***``.
    - Non-sensitive values are recursively processed: mappings recurse into
      ``redact``; lists and tuples recurse element-by-element; strings are
      passed through ``sanitize_text`` to catch inline ``key=value`` and
      bearer-token patterns.
    - Non-string mapping keys are preserved as-is; they are stringified only
      for the sensitivity check so integer-keyed dicts do not crash.
    """
    return {
        key: (_MASK if _is_sensitive(key) else _redact_value(value))
        for key, value in context.items()
    }


def sanitize_text(text: str) -> str:
    """Scrub ``key=value`` secret patterns and bearer tokens from free-form text.

    Two patterns are applied in sequence:

    - ``=`` separator: broad identifier match with ``_is_sensitive()`` callback,
      so non-sensitive words like ``count=10`` pass through. Handles compound
      and hyphenated keys (``s3_secret_access_key=``, ``api-key=``) and spaced
      separators (``password = hunter2``).
    - ``:`` separator (exact words): sensitive-word alternation only, avoiding
      greedy prose consumption. Handles ``password:hunter2`` and
      ``password: hunter2``.
    - ``:`` separator (compound keys): broad identifier restricted to keys
      containing at least one ``_``/``-``/``.``, so simple prose words never
      match. Handles ``s3_secret_access_key: AKIA...``, ``api-key: val``.
    - Bearer token pattern: ``Bearer <token>``.
    """
    out = _KV_EQUALS_PATTERN.sub(_kv_sub, text)
    out = _KV_COLON_PATTERN.sub(_kv_sub, out)
    out = _KV_COLON_COMPOUND_PATTERN.sub(_kv_sub, out)
    return _BEARER_PATTERN.sub(f"Bearer {_MASK}", out)
