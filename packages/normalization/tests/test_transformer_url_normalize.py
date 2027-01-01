from opencareerbazaar_normalization.transformers.url_normalize import normalize_url


def test_strips_tracking_params() -> None:
    got = normalize_url("https://Example.COM/Jobs/?utm_source=x&id=42&gclid=y")
    # canonicalize_url lowercases host, drops tracking params, trims trailing
    # slash on non-root paths.
    assert got == "https://example.com/Jobs?id=42"


def test_none_passthrough() -> None:
    assert normalize_url(None) is None


def test_invalid_url_returns_none() -> None:
    """Bad URLs become None so canonical columns don't carry garbage; the
    pipeline's validation pass records the raw value in
    extraction_metadata for traceability."""
    assert normalize_url("not a url") is None
    assert normalize_url("javascript:alert(1)") is None
    assert normalize_url("ftp://example.com") is None
    assert normalize_url("//example.com/path") is None
