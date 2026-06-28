"""Validate production portals.yml structure after M18 cap removal."""
from __future__ import annotations

import pytest
from jobfitengine_ingestion import load_portal_config


@pytest.fixture(scope="module")
def portals():
    doc = load_portal_config("config/portals.example.yml")
    return [p for p in doc.portals if p.enabled]


def test_all_enabled_portals_have_full_stage(portals):
    missing = [p.id for p in portals if p.discovery.full is None]
    assert not missing, f"portals missing full stage: {missing}"


def test_all_enabled_portals_have_incremental_stage(portals):
    missing = [p.id for p in portals if p.discovery.incremental is None]
    assert not missing, f"portals missing incremental stage: {missing}"


def test_no_full_stage_has_max_listings_cap(portals):
    capped = [p.id for p in portals if p.discovery.full and p.discovery.full.max_listings is not None]
    assert not capped, f"portals with max_listings on full stage: {capped}"


def test_no_incremental_stage_has_max_listings_cap(portals):
    capped = [
        p.id for p in portals
        if p.discovery.incremental and p.discovery.incremental.max_listings is not None
    ]
    assert not capped, f"portals with max_listings on incremental stage: {capped}"


def test_no_incremental_stage_has_interval_minutes(portals):
    with_interval = [
        p.id for p in portals
        if p.discovery.incremental and p.discovery.incremental.interval_minutes is not None
    ]
    assert not with_interval, (
        f"portals with interval_minutes on incremental stage (now controlled by settings): "
        f"{with_interval}"
    )


def test_all_full_stages_have_stop_when_seen_false(portals):
    wrong = [
        p.id for p in portals
        if p.discovery.full and p.discovery.full.stop_when_seen is not False
    ]
    assert not wrong, (
        f"portals whose full stage has stop_when_seen != false "
        f"(full sweeps must re-scrape all listings): {wrong}"
    )
