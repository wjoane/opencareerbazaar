# packages/deduplication/tests/test_merge_recency_fill.py
"""RecencyFillStrategy: most-recent-non-null wins per scalar field."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from opencareerbazaar_deduplication.contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
)
from opencareerbazaar_deduplication.enums import MatchReason
from opencareerbazaar_deduplication.merge.recency_fill import RecencyFillStrategy
from opencareerbazaar_shared.enums import (
    CefrLevel,
    EmploymentType,
    LanguageRequirement,
    RemotePolicy,
)


_T0 = datetime(2026, 5, 1, tzinfo=timezone.utc)


def _member(
    *,
    normalized_at: datetime,
    view: ClusterCanonicalView,
    locations: list[ClusterLocationRow] | None = None,
    languages: list[ClusterLanguageRow] | None = None,
) -> ClusterMember:
    return ClusterMember(
        job_id=uuid.uuid4(),
        normalized_at=normalized_at,
        view=view,
        locations=locations or [],
        languages=languages or [],
    )


def test_recency_fill_name() -> None:
    assert RecencyFillStrategy.name == "recency-fill-v1"


def test_single_member_returns_input() -> None:
    view = ClusterCanonicalView(title="t", description_markdown="d")
    member = _member(normalized_at=_T0, view=view)

    merged = RecencyFillStrategy().merge([member], match_reason=MatchReason.SINGLETON)

    assert merged.canonical.title == "t"
    assert merged.match_reason == MatchReason.SINGLETON
    assert merged.locations == []
    assert merged.languages == []


def test_most_recent_wins_per_scalar_field() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="Old Title",
            description_markdown="old desc",
            salary_min=Decimal("80000"),
            salary_max=Decimal("100000"),
            salary_currency="USD",
            remote_policy=RemotePolicy.HYBRID,
        ),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(
            title="New Title",
            description_markdown="new desc",
            salary_min=Decimal("90000"),
            salary_max=Decimal("110000"),
            salary_currency="USD",
            remote_policy=RemotePolicy.REMOTE,
        ),
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    assert merged.canonical.title == "New Title"
    assert merged.canonical.description_markdown == "new desc"
    assert merged.canonical.salary_min == Decimal("90000")
    assert merged.canonical.remote_policy == RemotePolicy.REMOTE


def test_older_fills_nulls_on_newer() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="t",
            description_markdown="d",
            salary_min=Decimal("80000"),
            salary_max=Decimal("100000"),
            salary_currency="USD",
            employment_type=EmploymentType.FULL_TIME,
        ),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(
            title="t-new",
            description_markdown="d-new",
            # No salary; should fall back to old member.
            employment_type=None,
        ),
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    assert merged.canonical.title == "t-new"
    assert merged.canonical.salary_min == Decimal("80000")
    assert merged.canonical.salary_currency == "USD"
    assert merged.canonical.employment_type == EmploymentType.FULL_TIME


def test_skills_unioned_case_insensitive_order_preserved() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="t",
            description_markdown="d",
            skills=["Python", "SQLAlchemy", "PostgreSQL"],
        ),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(
            title="t",
            description_markdown="d",
            skills=["python", "FastAPI", "Pydantic"],
        ),
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    # Most-recent first; case-insensitive dedup preserves first-seen casing.
    assert merged.canonical.skills == ["python", "FastAPI", "Pydantic", "SQLAlchemy", "PostgreSQL"]


def test_skills_all_none_yields_none() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d", skills=None),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d", skills=None),
    )
    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)
    assert merged.canonical.skills is None


def test_order_independence() -> None:
    a = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="t-a",
            description_markdown="d",
            salary_min=Decimal("80000"),
        ),
    )
    b = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t-b", description_markdown="d"),
    )

    merged_ab = RecencyFillStrategy().merge([a, b], match_reason=MatchReason.URL)
    merged_ba = RecencyFillStrategy().merge([b, a], match_reason=MatchReason.URL)

    assert merged_ab.canonical == merged_ba.canonical


def test_locations_unioned_distinct_triples() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        locations=[
            ClusterLocationRow(
                raw_text="Brussels, BE", country_iso2="BE", city="Brussels", is_primary=True
            ),
            ClusterLocationRow(raw_text="Paris, FR", country_iso2="FR", city="Paris"),
        ],
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        locations=[
            ClusterLocationRow(
                raw_text="Brussels (BE)", country_iso2="BE", city="Brussels", is_primary=True
            ),
            ClusterLocationRow(raw_text="Berlin, DE", country_iso2="DE", city="Berlin"),
        ],
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    # Three distinct (country, region, city) triples.
    assert len(merged.locations) == 3
    triples = {(loc.country_iso2, loc.region, loc.city) for loc in merged.locations}
    assert triples == {("BE", None, "Brussels"), ("FR", None, "Paris"), ("DE", None, "Berlin")}

    # raw_text on the BE row comes from the NEWER member.
    be_row = next(loc for loc in merged.locations if loc.country_iso2 == "BE")
    assert be_row.raw_text == "Brussels (BE)"
    assert be_row.is_primary is True

    # Exactly one is_primary across the cluster — the newer member's primary.
    primaries = [loc for loc in merged.locations if loc.is_primary]
    assert len(primaries) == 1
    assert primaries[0].country_iso2 == "BE"


def test_languages_most_restrictive_level_wins() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.PREFERRED,
                level=CefrLevel.B1,
                raw_text="English (B1)",
            ),
        ],
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.REQUIRED,
                level=CefrLevel.C1,
                raw_text="English (C1)",
            ),
            ClusterLanguageRow(
                language_iso639_1="fr",
                requirement=LanguageRequirement.PREFERRED,
                raw_text="French",
            ),
        ],
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)
    by_lang = {lang.language_iso639_1: lang for lang in merged.languages}

    # Most restrictive level wins (C1 > B1).
    assert by_lang["en"].level == CefrLevel.C1
    # Most restrictive requirement wins (required > preferred).
    assert by_lang["en"].requirement == LanguageRequirement.REQUIRED
    # Newer raw_text wins.
    assert by_lang["en"].raw_text == "English (C1)"

    # French exists only in the new member.
    assert by_lang["fr"].requirement == LanguageRequirement.PREFERRED


def test_equal_timestamps_break_tie_by_job_id() -> None:
    """Members with the same normalized_at must produce a deterministic winner."""
    uuid_lo = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    uuid_hi = uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")

    lo = ClusterMember(
        job_id=uuid_lo,
        normalized_at=_T0,
        view=ClusterCanonicalView(title="title-lo", description_markdown="d"),
        locations=[],
        languages=[],
    )
    hi = ClusterMember(
        job_id=uuid_hi,
        normalized_at=_T0,
        view=ClusterCanonicalView(title="title-hi", description_markdown="d"),
        locations=[],
        languages=[],
    )

    # uuid_hi > uuid_lo lexicographically; with reverse sort, hi is ordered first.
    merged_forward = RecencyFillStrategy().merge([lo, hi], match_reason=MatchReason.SINGLETON)
    merged_reverse = RecencyFillStrategy().merge([hi, lo], match_reason=MatchReason.SINGLETON)

    assert merged_forward.canonical.title == "title-hi"
    assert merged_reverse.canonical.title == "title-hi"


def test_languages_null_level_does_not_displace_known_level() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.REQUIRED,
                level=CefrLevel.B2,
                raw_text="English (B2)",
            )
        ],
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.REQUIRED,
                level=None,
                raw_text="English",
            )
        ],
    )
    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)
    by_lang = {lang.language_iso639_1: lang for lang in merged.languages}
    assert by_lang["en"].level == CefrLevel.B2
