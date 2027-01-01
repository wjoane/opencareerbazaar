"""Validate portals.example.yml structure after the discovery-stage merge (M19).

Full and incremental discovery no longer have separate config blocks — a
single ``discovery`` stage drives both, and mode-dependent behavior
(stop_when_seen, max_pages, max_listings) is hardcoded in
DiscoveryService rather than configured per portal. ``portals.example.yml``
is checked into the repo (unlike the real ``portals.yml``, which is
gitignored), so it's what CI validates.
"""
from __future__ import annotations

import pytest
from opencareerbazaar_ingestion import load_portal_config


@pytest.fixture(scope="module")
def portals():
    doc = load_portal_config("config/portals.example.yml")
    return [p for p in doc.portals if p.enabled]


def test_all_enabled_portals_have_discovery_start_urls(portals):
    missing = [p.id for p in portals if not p.discovery.start_urls]
    assert not missing, f"portals missing discovery start_urls: {missing}"


def test_no_enabled_portal_has_max_listings_cap(portals):
    capped = [p.id for p in portals if p.discovery.max_listings is not None]
    assert not capped, (
        f"portals with max_listings set (caps incremental runs, full runs "
        f"always ignore it): {capped}"
    )


def test_no_enabled_portal_has_interval_minutes(portals):
    with_interval = [p.id for p in portals if p.discovery.interval_minutes is not None]
    assert not with_interval, (
        f"portals with interval_minutes set (now controlled by settings): "
        f"{with_interval}"
    )
