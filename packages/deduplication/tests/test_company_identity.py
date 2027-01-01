from opencareerbazaar_deduplication.ats_registry import ATS_REGISTRY
from opencareerbazaar_deduplication.company_identity import (
    ATS_DOMAIN_DENYLIST,
    company_domain,
    extract_domain,
    is_denylisted_domain,
)


def test_extract_domain_strips_scheme_and_www():
    assert extract_domain("https://www.acme.com/careers") == "acme.com"
    assert extract_domain("http://acme.com") == "acme.com"


def test_extract_domain_handles_missing_scheme():
    assert extract_domain("acme.com/jobs/1") == "acme.com"


def test_extract_domain_keeps_subdomain():
    assert extract_domain("https://careers.acme.com") == "careers.acme.com"


def test_extract_domain_none_for_blank_or_junk():
    assert extract_domain(None) is None
    assert extract_domain("   ") is None
    assert extract_domain("not a url") is None  # no dot -> not a domain


def test_denylist_matches_host_and_subdomains():
    assert is_denylisted_domain("greenhouse.io") is True
    assert is_denylisted_domain("boards.greenhouse.io") is True
    assert is_denylisted_domain("acme.com") is False
    assert is_denylisted_domain(None) is False


def test_denylist_includes_every_registry_host():
    for system in ATS_REGISTRY.values():
        for host in system.host_suffixes:
            assert host in ATS_DOMAIN_DENYLIST


def test_denylist_keeps_non_templatable_ats_hosts():
    assert {"workday.com", "icims.com", "bamboohr.com"} <= ATS_DOMAIN_DENYLIST


def test_company_domain_returns_employer_host():
    assert company_domain("https://www.acme.com/careers") == "acme.com"
    assert company_domain("acme.com/jobs/1") == "acme.com"
    assert company_domain("https://careers.acme.com") == "careers.acme.com"


def test_company_domain_drops_denylisted_host():
    # A shared ATS/aggregator host identifies no single employer.
    assert company_domain("https://boards.greenhouse.io/acme") is None
    assert company_domain("https://jobs.lever.co/acme") is None


def test_company_domain_none_for_blank_or_junk():
    assert company_domain(None) is None
    assert company_domain("   ") is None
    assert company_domain("not a url") is None
