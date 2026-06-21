import pytest

from jobfitengine_deduplication.ats_registry import ATS_REGISTRY, AtsHit, match_ats


@pytest.mark.parametrize("url,expected", [
    ("https://jobs.ashbyhq.com/Deel/eef5c286-e727-4a37-ad15-629022a02950/application",
     AtsHit("ashby", "Deel")),
    ("https://jobs.ashbyhq.com/OpenAI", AtsHit("ashby", "OpenAI")),
    ("https://jobs.lever.co/netflix/abc-123", AtsHit("lever", "netflix")),
    ("https://api.lever.co/v0/postings/netflix?mode=json", AtsHit("lever", "netflix")),
    ("https://boards.greenhouse.io/stripe/jobs/12345", AtsHit("greenhouse", "stripe")),
    ("https://job-boards.greenhouse.io/stripe/jobs/12345", AtsHit("greenhouse", "stripe")),
    ("https://boards.greenhouse.io/embed/job_app?for=stripe&token=99",
     AtsHit("greenhouse", "stripe")),
])
def test_match_ats_extracts_system_and_slug(url, expected):
    assert match_ats(url) == expected


@pytest.mark.parametrize("url", [
    None, "", "not a url", "https://acme.com/careers/123",
    "https://www.linkedin.com/jobs/view/123", "https://jobs.ashbyhq.com/",
])
def test_match_ats_returns_none_for_non_ats_or_slugless(url):
    assert match_ats(url) is None


def test_match_ats_rejects_unsafe_slug():
    # An unsubstituted template token must not be mistaken for a slug.
    assert match_ats("https://jobs.ashbyhq.com/{site}/jobs") is None


def test_registry_contains_v1_systems():
    assert set(ATS_REGISTRY) == {"ashby", "lever", "greenhouse"}
