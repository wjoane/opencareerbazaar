"""Heuristic extractor: deterministic rules like ``first_email`` / ``first_url``.

Add new heuristic identifiers by registering them in ``_HEURISTICS``.
Each callable takes the haystack string and returns ``str | None``.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_URL_RE = re.compile(r"https?://[^\s)\"']+")


def _first_email(haystack: str) -> str | None:
    m = _EMAIL_RE.search(haystack)
    return m.group(0) if m else None


def _first_url(haystack: str) -> str | None:
    m = _URL_RE.search(haystack)
    return m.group(0) if m else None


_HEURISTICS: dict[str, Callable[[str], str | None]] = {
    "first_email": _first_email,
    "first_url": _first_url,
}


class HeuristicExtractor:
    name = "heuristic"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        heuristic_id = spec.value
        if not isinstance(heuristic_id, str) or heuristic_id not in _HEURISTICS:
            return ExtractionResult(
                found=False, strategy=self.name,
                error=f"unknown heuristic {heuristic_id!r}; allowed: {sorted(_HEURISTICS)}",
            )
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="heuristic strategy requires 'path'")
        haystack = _extract_path(ctx.envelope, spec.path)
        if not isinstance(haystack, str):
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=spec.path,
                                    error=f"path {spec.path!r} did not resolve to a string")
        value = _HEURISTICS[heuristic_id](haystack)
        return ExtractionResult(
            found=value is not None, raw_value=value, strategy=self.name,
            source_path=f"heuristic:{heuristic_id} on {spec.path}",
        )
