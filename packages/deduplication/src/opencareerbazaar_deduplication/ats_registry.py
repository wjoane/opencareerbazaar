"""ATS system registry: posting-URL → (system, slug) for templatable boards.

Depends only on the stdlib and ``opencareerbazaar_shared.text`` (itself stdlib-only).
The single source of truth for which applicant-tracking systems OpenCareerBazaar can
both *detect* (extract a company slug from a posting URL) and *scrape* via a
templated portal. The deduplication domain denylist is derived from this
registry's hosts — see ``company_identity.py``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from opencareerbazaar_shared.text import is_url_safe_slug


@dataclass(frozen=True)
class AtsSystem:
    system_id: str
    host_suffixes: tuple[str, ...]
    extract_slug: Callable[[str], str | None]


@dataclass(frozen=True)
class AtsHit:
    system_id: str
    slug: str


def _first_path_segment(url: str) -> str | None:
    seg = urlsplit(url).path.lstrip("/").split("/", 1)[0]
    return seg or None


def _lever_slug(url: str) -> str | None:
    path = urlsplit(url).path.lstrip("/")
    if path.startswith("v0/postings/"):
        path = path[len("v0/postings/"):]
    seg = path.split("/", 1)[0]
    return seg or None


def _greenhouse_slug(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.path.startswith("/embed/job_app"):
        values = parse_qs(parts.query).get("for")
        return values[0] if values else None
    return _first_path_segment(url)


def _subdomain_label(url: str, suffix: str) -> str | None:
    """Tenant label immediately left of ``suffix`` (``acme.recruitee.com`` -> ``acme``)."""
    host = (urlsplit(url).hostname or "").lower()
    if not host.endswith("." + suffix):
        return None
    label = host[: -(len(suffix) + 1)].rsplit(".", 1)[-1]
    return label or None


def _recruitee_slug(url: str) -> str | None:
    return _subdomain_label(url, "recruitee.com")


def _workable_slug(url: str) -> str | None:
    """Workable exposes both ``apply.workable.com/{slug}`` and ``{slug}.workable.com``."""
    host = (urlsplit(url).hostname or "").lower()
    if host in ("apply.workable.com", "www.workable.com", "workable.com"):
        return _first_path_segment(url)
    return _subdomain_label(url, "workable.com")


ATS_REGISTRY: dict[str, AtsSystem] = {
    "ashby": AtsSystem("ashby", ("ashbyhq.com",), _first_path_segment),
    "lever": AtsSystem("lever", ("lever.co",), _lever_slug),
    "greenhouse": AtsSystem("greenhouse", ("greenhouse.io",), _greenhouse_slug),
    "smartrecruiters": AtsSystem(
        "smartrecruiters", ("smartrecruiters.com",), _first_path_segment
    ),
    "recruitee": AtsSystem("recruitee", ("recruitee.com",), _recruitee_slug),
    "workable": AtsSystem("workable", ("workable.com",), _workable_slug),
}


def match_ats(url: str | None) -> AtsHit | None:
    """Return ``AtsHit(system, slug)`` for a posting URL, else ``None``.

    Matches only registry systems (those we can template + scrape). The host
    must equal or be a subdomain of a system's host suffix; the slug comes from
    that system's ``extract_slug`` and must be URL-safe.
    """
    if not url:
        return None
    candidate = url if "//" in url else "//" + url
    host = urlsplit(candidate).hostname
    if host is None:
        return None
    host = host.lower()
    for system in ATS_REGISTRY.values():
        if not any(host == s or host.endswith("." + s) for s in system.host_suffixes):
            continue
        slug = system.extract_slug(candidate)
        if slug and is_url_safe_slug(slug):
            return AtsHit(system.system_id, slug)
        return None
    return None
