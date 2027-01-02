from __future__ import annotations

import pytest

from opencareerbazaar_normalization.normalizers.location import normalize_locations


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
    assert {location.country_iso2 for location in locs} == {"BR", "CO", "PH"}
    assert sum(1 for location in locs if location.is_primary) == 1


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


@pytest.mark.parametrize(
    ("text", "city", "region", "country"),
    [
        ("Lyon, France", "Lyon", None, "FR"),
        ("Paris, Île-de-France, France", "Paris", "Île-de-France", "FR"),
        ("Stockholm, Stockholms län, Sverige", "Stockholm", "Stockholms län", "SE"),
        ("London, UK", "London", None, "GB"),
        ("California, United States", None, "California", "US"),
    ],
)
def test_place_ending_in_its_country(text, city, region, country) -> None:
    [location] = normalize_locations(text)
    assert (location.city, location.region, location.country_iso2) == (city, region, country)


def test_work_mode_before_a_country_is_not_a_city() -> None:
    [location] = normalize_locations("Remote, Germany")
    assert (location.city, location.country_iso2) == (None, "DE")
    assert location.is_primary is True


@pytest.mark.parametrize(
    ("text", "country"),
    [
        ("US Only", "US"),
        ("UK Only", "GB"),
        ("United States (Remote)", "US"),
        ("Remote-US", "US"),
        ("United States Remote", "US"),
        ("Remote (US)", "US"),
    ],
)
def test_wording_around_a_country(text, country) -> None:
    [location] = normalize_locations(text)
    assert (location.raw_text, location.country_iso2, location.city) == (text, country, None)


def test_a_country_named_twice_is_stored_once() -> None:
    assert len(normalize_locations("Mexico, Ciudad de México, Mexico")) == 1


def test_three_countries_stay_a_country_list() -> None:
    assert [loc.country_iso2 for loc in normalize_locations("USA, Canada, Mexico")] == [
        "US",
        "CA",
        "MX",
    ]


def test_semicolons_separate_places() -> None:
    locations = normalize_locations(
        "Remote, Ireland; Remote, Spain; San Jose, California, United States; Work From Home"
    )
    assert [(loc.city, loc.country_iso2, loc.is_primary) for loc in locations] == [
        (None, "IE", True),
        (None, "ES", False),
        ("San Jose", "US", False),
    ]


@pytest.mark.parametrize(
    ("text", "city", "region", "country"),
    [
        ("Fort Worth, Texas", "Fort Worth", "Texas", "US"),
        ("Toronto, Ontario", "Toronto", "Ontario", "CA"),
    ],
)
def test_city_with_a_full_state_name(text, city, region, country) -> None:
    [location] = normalize_locations(text)
    assert (location.city, location.region, location.country_iso2) == (city, region, country)


def test_unknown_places_keep_the_whole_text() -> None:
    [location] = normalize_locations("Head office; Warehouse")
    assert (location.raw_text, location.country_iso2) == ("Head office; Warehouse", None)
