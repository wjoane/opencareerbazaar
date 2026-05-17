from __future__ import annotations

from jobfitengine_normalization.contracts import NormalizedLocation
from jobfitengine_normalization.normalizers.location import normalize_locations


def test_anywhere_in_world() -> None:
    locs = normalize_locations("Anywhere in the World")
    assert len(locs) == 1
    loc = locs[0]
    assert loc.country_iso2 is None and loc.city is None and loc.is_primary is True


def test_us_city_state() -> None:
    locs = normalize_locations("Seattle, WA")
    assert len(locs) == 1
    assert locs[0].country_iso2 == "US"
    assert locs[0].region == "WA"
    assert locs[0].city == "Seattle"


def test_multi_country_remotive() -> None:
    locs = normalize_locations("Brazil, Colombia, Philippines")
    assert {l.country_iso2 for l in locs} == {"BR", "CO", "PH"}
    assert sum(1 for l in locs if l.is_primary) == 1


def test_remote_us_prefix() -> None:
    locs = normalize_locations("Remote - US")
    assert len(locs) == 1
    assert locs[0].country_iso2 == "US"
    assert locs[0].is_primary is True


def test_actiris_be() -> None:
    locs = normalize_locations("9000 - Gand", country_hint="BE")
    assert locs[0].country_iso2 == "BE"
    assert locs[0].city == "Gand"


def test_none_returns_empty() -> None:
    assert normalize_locations(None) == []
    assert normalize_locations("") == []
