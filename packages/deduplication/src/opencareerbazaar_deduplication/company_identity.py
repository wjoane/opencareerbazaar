"""Company identity helpers for deduplication: domain key + ATS denylist.

Pure, stdlib-only. Used by the company resolver to match employers by
website domain while ignoring shared applicant-tracking-system /
aggregator hosts (which would otherwise merge unrelated employers).
"""

from __future__ import annotations

from urllib.parse import urlparse

from opencareerbazaar_deduplication.ats_registry import ATS_REGISTRY

# ATS/aggregator hosts that are NOT templatable boards (no slug extraction /
# scraper yet) but must still suppress the company domain-match tier. Hosts that
# became templatable (ashby, lever, greenhouse, smartrecruiters, recruitee,
# workable) are contributed via the registry below instead of being listed here.
_EXTRA_DENYLIST_HOSTS: frozenset[str] = frozenset(
    {
        "bamboohr.com",
        "breezy.hr",
        "workday.com",
        "myworkdayjobs.com",
        "teamtailor.com",
        "personio.com",
        "jobvite.com",
        "icims.com",
    }
)

# Templatable systems contribute their hosts via the registry so the two never
# drift; the rest are listed above. Subdomains are covered by
# ``is_denylisted_domain`` suffix matching.
ATS_DOMAIN_DENYLIST: frozenset[str] = _EXTRA_DENYLIST_HOSTS | frozenset(
    suffix for system in ATS_REGISTRY.values() for suffix in system.host_suffixes
)


def extract_domain(website_url: str | None) -> str | None:
    """Lowercased host (minus a leading ``www.``) of a URL, or ``None``.

    Returns ``None`` for missing/blank/unparseable input or any host
    without a dot. Uses the full host (no public-suffix reduction):
    ``careers.acme.com`` and ``acme.com`` are intentionally distinct.
    """
    if not website_url or not website_url.strip():
        return None
    raw = website_url.strip()
    if "//" not in raw:
        raw = "//" + raw  # treat "acme.com/x" as a netloc, not a path
    host = urlparse(raw).hostname
    if not host:
        return None
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    if "." not in host:
        return None
    return host


def is_denylisted_domain(host: str | None) -> bool:
    """True when ``host`` is, or is a subdomain of, a denylisted host."""
    if not host:
        return False
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in ATS_DOMAIN_DENYLIST)


def company_domain(website_url: str | None) -> str | None:
    """Domain to persist/match for a *single employer*, or ``None``.

    The host from :func:`extract_domain`, unless it is a shared ATS /
    aggregator host (those identify no single employer and would merge
    unrelated companies). Use this — not :func:`extract_domain` — wherever a
    company ``domain`` is stored or used as a match key, so a denylisted host
    is never persisted as if it identified one company.
    """
    domain = extract_domain(website_url)
    if domain is None or is_denylisted_domain(domain):
        return None
    return domain
