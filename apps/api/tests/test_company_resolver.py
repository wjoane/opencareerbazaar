from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.models import canonical
from app.services.normalization.company_resolver import CompanyResolver


def _company(
    db, name, *, name_canonical, match_key=None, domain=None, website_url=None, created_at=None
):
    row = canonical.Company(
        name_canonical=name_canonical,
        display_name=name,
        match_key=match_key,
        domain=domain,
        website_url=website_url,
        created_at=created_at or datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    db.add(row)
    db.flush()
    return row


def test_resolve_creates_new_when_no_match(db):
    company = CompanyResolver(db).resolve(name="Brand New Co")
    assert company.id is not None
    assert company.match_key == "brand new"  # 'co' suffix stripped


def test_resolve_matches_by_match_key(db):
    existing = _company(db, "Acme", name_canonical="acme", match_key="acme")
    resolved = CompanyResolver(db).resolve(name="Acme, Inc.")
    assert resolved.id == existing.id


def test_resolve_matches_by_domain_when_names_differ(db):
    existing = _company(db, "Acme", name_canonical="acme", match_key="acme", domain="acme.com")
    resolved = CompanyResolver(db).resolve(
        name="Acme Worldwide",
        website_url="https://www.acme.com/jobs",
    )
    assert resolved.id == existing.id


def test_resolve_skips_denylisted_ats_domain(db):
    a = _company(
        db, "Alpha", name_canonical="alpha", match_key="alpha", domain="boards.greenhouse.io"
    )
    resolved = CompanyResolver(db).resolve(
        name="Beta",
        website_url="https://boards.greenhouse.io/beta",
    )
    assert resolved.id != a.id  # different employers on a shared ATS stay split


def test_resolve_fuzzy_matches_above_threshold(db):
    # One deletion over 23 chars => 1 - 1/23 ≈ 96, clears the 95 threshold.
    existing = _company(
        db,
        "Acme Software Solutions",
        name_canonical="acme software solutions",
        match_key="acme software solutions",
    )
    resolved = CompanyResolver(db).resolve(name="Acme Software Solutons")  # one typo
    assert resolved.id == existing.id


def test_resolve_honors_explicit_fuzzy_threshold(db):
    existing = _company(
        db,
        "Acme Software Solutions",
        name_canonical="acme software solutions",
        match_key="acme software solutions",
    )
    # Two deletions over 23 chars => ~91: below the 95 default, at/above a 90 override.
    resolved = CompanyResolver(db, fuzzy_threshold=90).resolve(name="Acme Softwre Solutons")
    assert resolved.id == existing.id


def test_resolve_fuzzy_below_threshold_creates_new(db):
    _company(db, "Acme Software", name_canonical="acme software", match_key="acme software")
    resolved = CompanyResolver(db).resolve(name="Acme Hardware Group")
    assert resolved.match_key == "acme hardware group"


def test_resolve_fuzzy_ambiguous_creates_new(db):
    _company(db, "Acme Softwarea", name_canonical="acme softwarea", match_key="acme softwarea")
    _company(db, "Acme Softwareb", name_canonical="acme softwareb", match_key="acme softwareb")
    resolved = CompanyResolver(db).resolve(name="Acme Software")
    # Two distinct companies score >= 95 -> ambiguous -> never auto-merge.
    assert resolved.match_key == "acme software"


def test_resolve_survivor_is_oldest_on_match_key_tie(db):
    old = _company(
        db,
        "Acme",
        name_canonical="acme-1",
        match_key="acme",
        created_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    _company(
        db,
        "Acme",
        name_canonical="acme-2",
        match_key="acme",
        created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
    )
    resolved = CompanyResolver(db).resolve(name="Acme")
    assert resolved.id == old.id


def test_resolve_collision_on_name_canonical_reuses_existing(db):
    existing = _company(db, "Acme", name_canonical="acme", match_key="zzz")
    resolved = CompanyResolver(db).resolve(name="Acme")
    assert resolved.id == existing.id  # create hit the unique guard, re-queried


def test_company_ats_fields_roundtrip(db):
    db.add(
        canonical.Company(
            name_canonical="deel",
            display_name="Deel",
            match_key="deel",
            ats_portal="ashby",
            ats_slug="Deel",
        )
    )
    db.flush()
    row = db.execute(
        select(canonical.Company).where(
            canonical.Company.ats_portal == "ashby",
            canonical.Company.ats_slug == "Deel",
        )
    ).scalar_one()
    assert row.display_name == "Deel"


def test_by_ats_board_matches_the_exact_board(db):
    board = _company(db, "DuckDuckGo", name_canonical="duckduckgo", match_key="duckduckgo")
    board.ats_portal, board.ats_slug = "ashby", "duck-duck-go"
    db.flush()
    resolver = CompanyResolver(db)
    assert resolver.by_ats_board("ashby", "duck-duck-go") is board
    assert resolver.by_ats_board("lever", "duck-duck-go") is None
