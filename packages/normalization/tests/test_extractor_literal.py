from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.literal import LiteralExtractor


def test_returns_configured_value() -> None:
    ext = LiteralExtractor()
    res = ext.extract(
        FieldStrategy(strategy="literal", value="full_time"),
        ExtractorContext(raw={}, envelope={}),
    )
    assert res.found and res.raw_value == "full_time"
    assert res.source_path == "<literal>"


def test_none_value_is_still_found() -> None:
    """A literal None is a real value (e.g., 'this portal never sets X')."""
    ext = LiteralExtractor()
    res = ext.extract(
        FieldStrategy(strategy="literal", value=None),
        ExtractorContext(raw={}, envelope={}),
    )
    assert res.found and res.raw_value is None
