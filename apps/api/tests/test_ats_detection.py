from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import canonical
from app.services.normalization.ats_detection import AtsDetectionService
from opencareerbazaar_normalization import FieldMappingConfig, FieldStrategy

_ACTIVE = {"ashby"}
_VERIFIED = datetime(2026, 5, 30, tzinfo=timezone.utc)


def _config(**fields):
    return FieldMappingConfig(
        fields={k: [FieldStrategy(strategy="jsonpath", path=v)] for k, v in fields.items()}
    )


def _envelope(canonical_url="https://wwr.com/jobs/x", **raw):
    return {"canonical_url": canonical_url, "raw": raw}


def _detect(
    db,
    *,
    is_ats_portal=False,
    active=_ACTIVE,
    envelope,
    config,
    canonical_url="https://wwr.com/jobs/x",
):
    return AtsDetectionService(db).detect(
        is_ats_portal=is_ats_portal,
        active_ats_systems=active,
        envelope=envelope,
        config=config,
        canonical_url=canonical_url,
    )


def test_ats_portal_never_skips(db: Session):
    res = _detect(
        db,
        is_ats_portal=True,
        envelope=_envelope(company="Deel", apply="https://jobs.ashbyhq.com/Deel/x"),
        config=_config(company_name="raw.company", apply_url="raw.apply"),
    )
    assert res.skipped is False


def _verified_board(db: Session, slug: str) -> canonical.Company:
    company = canonical.Company(
        name_canonical=slug.lower(),
        display_name=slug,
        match_key=slug.lower(),
        ats_portal="ashby",
        ats_slug=slug,
        ats_verified_at=_VERIFIED,
    )
    db.add(company)
    db.flush()
    return company


def test_link_to_a_new_board_registers_company_and_keeps_the_job(db: Session):
    """Nobody has seen jobs on the board yet, so skipping could lose this one."""
    res = _detect(
        db,
        envelope=_envelope(company="Deel", apply="https://jobs.ashbyhq.com/Deel/abc"),
        config=_config(company_name="raw.company", apply_url="raw.apply"),
    )
    assert res.skipped is False
    company = db.scalars(select(canonical.Company)).one()
    assert (company.ats_portal, company.ats_slug) == ("ashby", "Deel")
    assert company.ats_verified_at is None


def test_company_with_an_unverified_board_is_not_skipped_by_name(db: Session):
    _verified_board(db, "Deel").ats_verified_at = None
    db.flush()
    res = _detect(
        db, envelope=_envelope(company="Deel"), config=_config(company_name="raw.company")
    )
    assert res.skipped is False


def test_company_already_on_ats_skips_without_link(db: Session):
    db.add(
        canonical.Company(
            name_canonical="deel",
            display_name="Deel",
            match_key="deel",
            ats_portal="ashby",
            ats_slug="Deel",
            ats_verified_at=_VERIFIED,
        )
    )
    db.flush()
    res = _detect(
        db, envelope=_envelope(company="Deel"), config=_config(company_name="raw.company")
    )
    assert res.skipped is True and res.reason == "company already on ATS"


def test_already_on_ats_prefers_bound_duplicate_over_unbound(db: Session):
    """Forward-only dedup leaves match_key duplicates; pick the bound one."""
    db.add_all(
        [
            canonical.Company(
                name_canonical="deel a", display_name="Deel A", match_key="deel", ats_portal=None
            ),
            canonical.Company(
                name_canonical="deel b",
                display_name="Deel B",
                match_key="deel",
                ats_portal="ashby",
                ats_slug="Deel",
                ats_verified_at=_VERIFIED,
            ),
        ]
    )
    db.flush()
    res = _detect(
        db, envelope=_envelope(company="Deel"), config=_config(company_name="raw.company")
    )
    assert res.skipped is True and res.reason == "company already on ATS"
    assert (res.ats_system, res.ats_slug) == ("ashby", "Deel")


def test_already_on_ats_breaks_ties_by_id(db: Session):
    """Two bound duplicates: the lowest id wins, independent of insert order."""
    low = uuid.UUID("00000000-0000-0000-0000-000000000001")
    high = uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")
    db.add_all(
        [
            canonical.Company(
                id=high,
                name_canonical="deel high",
                display_name="Deel High",
                match_key="deel",
                ats_portal="ashby",
                ats_slug="DeelHigh",
                ats_verified_at=_VERIFIED,
            ),
            canonical.Company(
                id=low,
                name_canonical="deel low",
                display_name="Deel Low",
                match_key="deel",
                ats_portal="ashby",
                ats_slug="DeelLow",
                ats_verified_at=_VERIFIED,
            ),
        ]
    )
    db.flush()
    res = _detect(
        db, envelope=_envelope(company="Deel"), config=_config(company_name="raw.company")
    )
    assert res.company_id == low
    assert (res.ats_system, res.ats_slug) == ("ashby", "DeelLow")


def test_same_name_distinct_domains_does_not_skip(db: Session):
    """Two genuinely distinct employers share a match_key but have different
    domains; one is on an active ATS. The name alone cannot tell which employer
    this listing belongs to, so it must NOT be skipped — a false skip silently
    drops a real job, whereas continuing only yields a possibly-redundant
    version that downstream dedup reconciles."""
    db.add_all(
        [
            canonical.Company(
                name_canonical="acme corp",
                display_name="Acme Corp",
                match_key="acme",
                domain="acme.com",
                ats_portal="ashby",
                ats_slug="Acme",
                ats_verified_at=_VERIFIED,
            ),
            canonical.Company(
                name_canonical="acme labs",
                display_name="Acme Labs",
                match_key="acme",
                domain="acme-labs.io",
                ats_portal=None,
            ),
        ]
    )
    db.flush()
    res = _detect(
        db, envelope=_envelope(company="Acme"), config=_config(company_name="raw.company")
    )
    assert res.skipped is False


def test_same_name_compatible_domains_still_skips(db: Session):
    """A shared match_key with at most one distinct domain is treated as one
    employer (a forward-only dedup split), so the bound row still skips."""
    db.add_all(
        [
            canonical.Company(
                name_canonical="deel a",
                display_name="Deel A",
                match_key="deel",
                domain=None,
                ats_portal="ashby",
                ats_slug="Deel",
                ats_verified_at=_VERIFIED,
            ),
            canonical.Company(
                name_canonical="deel b",
                display_name="Deel B",
                match_key="deel",
                domain="deel.com",
                ats_portal=None,
            ),
        ]
    )
    db.flush()
    res = _detect(
        db, envelope=_envelope(company="Deel"), config=_config(company_name="raw.company")
    )
    assert res.skipped is True and res.reason == "company already on ATS"


def test_company_on_inactive_ats_does_not_skip_via_lookup(db: Session):
    """A stored company bound to an *inactive* ATS is not 'already on ATS'."""
    db.add(
        canonical.Company(
            name_canonical="deel",
            display_name="Deel",
            match_key="deel",
            ats_portal="lever",
            ats_slug="Deel",
            ats_verified_at=_VERIFIED,
        )
    )
    db.flush()
    res = _detect(
        db, envelope=_envelope(company="Deel"), config=_config(company_name="raw.company")
    )
    assert res.skipped is False


@pytest.mark.parametrize(
    ("stored_system", "stored_slug", "active"),
    [
        ("lever", "DeelOnLever", {"ashby", "lever"}),
        ("lever", "DeelOnLever", {"ashby"}),
        ("ashby", "DeelLabs", {"ashby"}),
    ],
    ids=["other-active-ats", "other-inactive-ats", "other-board-same-ats"],
)
def test_link_to_unregistered_board_does_not_skip(
    db: Session, stored_system: str, stored_slug: str, active: set[str]
):
    """The linked board is never scraped when the company is bound to another
    one, so skipping would lose the job. The stored binding stays unchanged."""
    company = canonical.Company(
        name_canonical="deel",
        display_name="Deel",
        match_key="deel",
        ats_portal=stored_system,
        ats_slug=stored_slug,
    )
    db.add(company)
    db.flush()
    res = _detect(
        db,
        active=active,
        envelope=_envelope(company="Deel", apply="https://jobs.ashbyhq.com/Deel/abc"),
        config=_config(company_name="raw.company", apply_url="raw.apply"),
    )
    assert res.skipped is False
    assert (company.ats_portal, company.ats_slug) == (stored_system, stored_slug)


def test_link_to_registered_board_skips(db: Session):
    company = _verified_board(db, "Deel")
    res = _detect(
        db,
        envelope=_envelope(company="Deel", apply="https://jobs.ashbyhq.com/Deel/abc"),
        config=_config(company_name="raw.company", apply_url="raw.apply"),
    )
    assert res.skipped is True and res.reason == "ATS link detected"
    assert res.company_id == company.id


def test_canonical_url_hit_skips(db: Session):
    _verified_board(db, "Globex")
    res = _detect(
        db,
        canonical_url="https://jobs.ashbyhq.com/Globex/77",
        envelope=_envelope(canonical_url="https://jobs.ashbyhq.com/Globex/77", company="Globex"),
        config=_config(company_name="raw.company"),
    )
    assert res.skipped is True
    assert (res.ats_system, res.ats_slug) == ("ashby", "Globex")


def test_description_scan_hit_skips(db: Session):
    _verified_board(db, "Acme")
    body = "<p>Apply <a href='https://jobs.ashbyhq.com/Acme/9'>here</a></p>"
    res = _detect(
        db,
        envelope=_envelope(company="Acme", body=body),
        config=_config(company_name="raw.company", description_html="raw.body"),
    )
    assert res.skipped is True
    assert (res.ats_system, res.ats_slug) == ("ashby", "Acme")


def test_inactive_system_does_not_skip(db: Session):
    res = _detect(
        db,
        active=set(),
        envelope=_envelope(company="Deel", apply="https://jobs.ashbyhq.com/Deel/abc"),
        config=_config(company_name="raw.company", apply_url="raw.apply"),
    )
    assert res.skipped is False


def _example_config_path():
    from pathlib import Path

    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "config" / "portals.example.yml"
        if candidate.exists():
            return candidate
    raise RuntimeError("config/portals.example.yml not found")


def test_example_ats_portals_are_known_registry_systems():
    """Every templated ATS portal in the tracked example maps to a registry system."""
    from opencareerbazaar_deduplication import ATS_REGISTRY
    from opencareerbazaar_ingestion import load_portal_config

    doc = load_portal_config(_example_config_path())
    ats_portals = [p for p in doc.portals if p.ats is not None]
    assert {p.id for p in ats_portals} >= {"ashby", "lever", "greenhouse"}
    for p in ats_portals:
        assert p.ats.system in ATS_REGISTRY, (
            f"portal {p.id!r} declares unknown ats.system {p.ats.system!r}"
        )


def test_no_ats_continues_and_creates_no_company(db: Session):
    res = _detect(
        db,
        envelope=_envelope(company="Plain Co", apply="https://plainco.com/apply"),
        config=_config(company_name="raw.company", apply_url="raw.apply"),
    )
    assert res.skipped is False
    count = db.execute(select(func.count()).select_from(canonical.Company)).scalar_one()
    assert count == 0  # continue path leaves company creation to persist
