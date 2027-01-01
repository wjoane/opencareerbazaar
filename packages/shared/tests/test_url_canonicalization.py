from opencareerbazaar_shared.urls import canonicalize_url, resolve_url


def test_resolve_relative_against_source_page() -> None:
    assert (
        resolve_url("/jobs/123", source_page_url="https://careers.example.com/jobs", base_url="")
        == "https://careers.example.com/jobs/123"
    )


def test_resolve_falls_back_to_base_url() -> None:
    assert (
        resolve_url("/jobs/123", source_page_url=None, base_url="https://careers.example.com")
        == "https://careers.example.com/jobs/123"
    )


def test_canonicalize_lowercases_scheme_and_host() -> None:
    assert (
        canonicalize_url("HTTPS://Careers.Example.COM/jobs/123")
        == "https://careers.example.com/jobs/123"
    )


def test_canonicalize_drops_default_port() -> None:
    assert (
        canonicalize_url("https://careers.example.com:443/jobs/123")
        == "https://careers.example.com/jobs/123"
    )


def test_canonicalize_keeps_nondefault_port() -> None:
    assert (
        canonicalize_url("http://localhost:8080/jobs/1")
        == "http://localhost:8080/jobs/1"
    )


def test_canonicalize_strips_tracking_params_and_sorts() -> None:
    out = canonicalize_url(
        "https://careers.example.com/jobs/123?utm_source=linkedin&team=eng&gclid=abc&seat=remote"
    )
    assert out == "https://careers.example.com/jobs/123?seat=remote&team=eng"


def test_canonicalize_trims_trailing_slash_but_keeps_root() -> None:
    assert canonicalize_url("https://careers.example.com/jobs/123/") == (
        "https://careers.example.com/jobs/123"
    )
    assert canonicalize_url("https://careers.example.com/") == "https://careers.example.com/"


def test_canonicalize_drops_fragment() -> None:
    assert (
        canonicalize_url("https://careers.example.com/jobs/123#apply")
        == "https://careers.example.com/jobs/123"
    )


def test_canonicalize_is_idempotent() -> None:
    once = canonicalize_url(
        "HTTPS://Careers.Example.COM/jobs/123/?utm_source=x&team=eng#frag"
    )
    twice = canonicalize_url(once)
    assert once == twice
