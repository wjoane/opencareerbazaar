"""Canonical-JSON SHA-256 hashing for rescrape change detection."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(payload: Any) -> str:
    """Serialize ``payload`` with sorted keys and compact separators.

    Non-JSON-native types (e.g. ``datetime``) fall back to ``str`` so the
    function never raises on a structured raw payload coming from a scraper.
    """

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def compute_content_hash(raw: Any) -> str:
    """Return a stable ``sha256:<hex>`` digest for the canonical raw payload."""

    blob = canonical_json(raw).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()
