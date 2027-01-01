import pytest

from opencareerbazaar_ingestion.robots import RobotsRules

_AGENT = "opencareerbazaar-ingestion/0.1 (+https://github.com/wjoane/opencareerbazaar)"


@pytest.mark.parametrize(
    ("robots", "path", "allowed"),
    [
        ("User-agent: *\nDisallow: /private", "/private/a", False),
        ("User-agent: *\nDisallow: /private", "/public", True),
        ("User-agent: *\nDisallow: *motsCles=*", "/search?motsCles=dev", False),
        ("User-agent: *\nDisallow: *motsCles=*", "/search?range=0-9", True),
        ("User-agent: *\nDisallow: /*.pdf$", "/a.pdf", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/a.pdf?x=1", True),
        ("User-agent: *\nDisallow: /jobs\nAllow: /jobs/public", "/jobs/public/1", True),
        ("User-agent: *\nDisallow: /a\nAllow: /a", "/a", True),
        ("User-agent: *\nDisallow:", "/anything", True),
        ("", "/anything", True),
        ("User-agent: other\nDisallow: /", "/a", True),
        (
            "User-agent: *\nAllow: /\n\nUser-agent: opencareerbazaar-ingestion\nDisallow: /a",
            "/a",
            False,
        ),
        ("User-agent: other\nUser-agent: *\nDisallow: /a # note", "/a", False),
        ("User-agent: *\nDisallow: /s\u00f8k", "/s%C3%B8k", False),
    ],
)
def test_can_fetch(robots: str, path: str, allowed: bool) -> None:
    assert RobotsRules(robots).can_fetch(_AGENT, "https://x.example" + path) is allowed
