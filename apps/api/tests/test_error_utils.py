import pytest

from app.services.ingestion._error_utils import _sanitize_error


@pytest.mark.parametrize(
    "error,must_contain,must_exclude",
    [
        # Plain text — unchanged
        ("Connection reset by peer", ["Connection reset by peer"], []),
        # URL with no query string — unchanged
        (
            "HTTP 404 https://api.example.com/jobs/abc",
            ["https://api.example.com/jobs/abc"],
            [],
        ),
        # Non-sensitive query params preserved; sensitive value redacted
        (
            "HTTP 403 https://api.example.com/endpoint?api_key=mysecret&page=1",
            ["page=1"],
            ["mysecret"],
        ),
        # S3 presigned URL — signature redacted, non-sensitive param preserved
        (
            "NoSuchKey: https://s3.amazonaws.com/bucket/key"
            "?X-Amz-Signature=FAKESIG&X-Amz-Expires=900",
            ["X-Amz-Expires=900"],
            ["FAKESIG"],
        ),
        # S3 credential redacted
        (
            "error https://s3.aws.com/b/k?X-Amz-Credential=AKIAIOSFODNN7EXAMPLE&X-Amz-Expires=3600",
            ["X-Amz-Expires=3600"],
            ["AKIAIOSFODNN7EXAMPLE"],
        ),
        # Token param — redacted
        (
            "unauthorized https://api.example.com/v1?access_token=tok123&limit=50",
            ["limit=50"],
            ["tok123"],
        ),
        # Multiple URLs in one string — both sanitized
        (
            "retry https://a.example.com/?key=k1 then https://b.example.com/?key=k2",
            [],
            ["k1", "k2"],
        ),
        # URL embedded in parentheses — closing ')' must not be captured in URL
        (
            "error (https://api.example.com/?api_key=HIDDEN&page=2) retrying",
            ["page=2", "retrying"],
            ["HIDDEN"],
        ),
    ],
)
def test_sanitize_error(error: str, must_contain: list, must_exclude: list) -> None:
    result = _sanitize_error(error)
    for fragment in must_contain:
        assert fragment in result, f"expected {fragment!r} in result {result!r}"
    for fragment in must_exclude:
        assert fragment not in result, f"expected {fragment!r} absent from result {result!r}"


def test_sanitize_before_truncation() -> None:
    """Sensitive value inside the first 2000 chars must be redacted before truncation.

    If truncation were applied first, the sensitive value would survive in the
    truncated string. Sanitize → truncate ordering prevents this.
    """
    # "SECRET" falls at positions 1993-1998 in the raw string (within the 2000-char window).
    # The URL extends well beyond 2000 chars so a truncate-first approach would
    # still include the secret in error[:2000].
    padding = "x" * 1960
    secret_url = "https://api.example.com/?api_key=SECRET" + "Y" * 100
    error = padding + secret_url
    assert "SECRET" in error[:2000]  # confirm the secret is in the raw window
    sanitized = _sanitize_error(error)
    assert "SECRET" not in sanitized[:2000]  # must be gone after sanitize
