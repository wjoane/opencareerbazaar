"""Contract tests for :class:`RawScrapeResult`.

These pin the boundary between fresh in-memory construction (strict)
and on-disk legacy loads (lenient). A scraper that omits
``canonical_url`` should fail loudly; an artifact written before the
field existed should still load through the store's ``get`` path.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from opencareerbazaar_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    SourceTrace,
)


def _envelope(**overrides: object) -> dict:
    base = {
        "portal_id": "demo",
        "listing_url": "https://example.com/jobs/abc",
        "external_id": "abc",
        "driver": "json_api",
        "fetched_at": "2026-05-15T12:00:00+00:00",
        "http": {"status_code": 200, "final_url": "https://example.com/jobs/abc"},
        "content_hash": "sha256:0",
        "raw": {"title": "Engineer"},
        "source_trace": {"paths": {"title": "text"}, "partial": False},
    }
    base.update(overrides)
    return base


def test_constructor_requires_canonical_url() -> None:
    """A scraper that forgets ``canonical_url`` must get a ValidationError.

    Earlier iterations backfilled missing values from ``listing_url`` via
    a pre-validator. That hid bugs where a driver's ``_build_result`` call
    dropped the canonical URL — the dedup key for ``source_listing_refs``.
    The strict constructor surfaces those bugs at the point of contact.
    """

    with pytest.raises(ValidationError):
        RawScrapeResult(
            portal_id="demo",
            listing_url="https://example.com/jobs/abc",
            # canonical_url deliberately omitted.
            external_id="abc",
            driver="json_api",
            fetched_at=datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc),
            http=HttpEnvelope(status_code=200, final_url="https://example.com/jobs/abc"),
            content_hash="sha256:0",
            raw={"title": "Engineer"},
            source_trace=SourceTrace(paths={"title": "text"}, partial=False),
        )


def test_model_validate_also_requires_canonical_url() -> None:
    """``model_validate`` is what new code uses for round-trips and tests.

    It must stay strict so an accidental ``scrape.model_dump()`` →
    ``model_validate(...)`` round-trip after stripping ``canonical_url``
    cannot succeed. Only the explicit ``from_envelope`` path migrates.
    """

    with pytest.raises(ValidationError):
        RawScrapeResult.model_validate(_envelope())


def test_from_envelope_migrates_legacy_dicts_via_listing_url() -> None:
    """Legacy on-disk JSON (pre-canonical_url) must still load.

    ``from_envelope`` is the only place that backfills, and it does so
    by copying ``listing_url`` — matching what those artifacts saw when
    they were written, when ``canonical_url`` did not yet exist as a
    distinct concept.
    """

    result = RawScrapeResult.from_envelope(_envelope())
    assert result.canonical_url == "https://example.com/jobs/abc"


def test_from_envelope_preserves_canonical_url_when_present() -> None:
    """New-shape envelopes round-trip unchanged."""

    result = RawScrapeResult.from_envelope(
        _envelope(canonical_url="https://example.com/jobs/abc?canonical=1")
    )
    assert result.canonical_url == "https://example.com/jobs/abc?canonical=1"
