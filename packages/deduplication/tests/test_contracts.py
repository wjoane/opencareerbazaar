# packages/deduplication/tests/test_contracts.py
"""Pydantic contracts for cluster persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from opencareerbazaar_deduplication.contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
    MergedCluster,
)
from opencareerbazaar_deduplication.enums import MatchReason
from opencareerbazaar_shared.enums import (
    CefrLevel,
    EmploymentType,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
)


def test_cluster_canonical_view_minimal() -> None:
    view = ClusterCanonicalView(
        title="Senior Engineer",
        description_markdown="A job.",
    )
    assert view.title == "Senior Engineer"
    assert view.salary_min is None
    assert view.skills is None


def test_cluster_canonical_view_full() -> None:
    view = ClusterCanonicalView(
        title="Senior Engineer",
        description_markdown="A job.",
        description_plain="A job.",
        posted_at=datetime(2026, 5, 18, tzinfo=timezone.utc),
        employment_type=EmploymentType.FULL_TIME,
        remote_policy=RemotePolicy.REMOTE,
        salary_min=Decimal("100000.00"),
        salary_max=Decimal("150000.00"),
        salary_currency="USD",
        salary_period=SalaryPeriod.YEARLY,
        skills=["python", "sqlalchemy"],
    )
    assert view.salary_min == Decimal("100000.00")
    assert view.skills == ["python", "sqlalchemy"]


def test_cluster_canonical_view_salary_range_invalid() -> None:
    with pytest.raises(ValidationError):
        ClusterCanonicalView(
            title="Senior Engineer",
            description_markdown="x",
            salary_min=Decimal("200000.00"),
            salary_max=Decimal("100000.00"),
        )


def test_cluster_location_row() -> None:
    loc = ClusterLocationRow(
        raw_text="Brussels, Belgium",
        country_iso2="BE",
        city="Brussels",
        is_primary=True,
    )
    assert loc.country_iso2 == "BE"
    assert loc.is_primary is True


def test_cluster_language_row_min() -> None:
    lang = ClusterLanguageRow(
        language_iso639_1="EN",
        requirement=LanguageRequirement.REQUIRED,
        raw_text="English",
    )
    # Iso codes lowercased on validation (mirrors normalization contract).
    assert lang.language_iso639_1 == "en"
    assert lang.level is None


def test_cluster_language_row_with_level() -> None:
    lang = ClusterLanguageRow(
        language_iso639_1="fr",
        requirement=LanguageRequirement.PREFERRED,
        level=CefrLevel.B2,
        raw_text="French",
    )
    assert lang.level == CefrLevel.B2


def test_merged_cluster_carries_all_parts() -> None:
    merged = MergedCluster(
        canonical=ClusterCanonicalView(
            title="t",
            description_markdown="d",
        ),
        locations=[
            ClusterLocationRow(raw_text="Remote", country_iso2="US", is_primary=True),
        ],
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.REQUIRED,
                raw_text="English",
            ),
        ],
        match_reason=MatchReason.SINGLETON,
    )
    assert merged.match_reason == MatchReason.SINGLETON
    assert len(merged.locations) == 1
    assert len(merged.languages) == 1


def test_cluster_member_dataclass() -> None:
    # ClusterMember is a plain Pydantic model (no SQLAlchemy types) so
    # the merge strategy can take members assembled from any source.
    import uuid

    member = ClusterMember(
        job_id=uuid.uuid4(),
        normalized_at=datetime(2026, 5, 18, tzinfo=timezone.utc),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        locations=[],
        languages=[],
    )
    assert member.view.title == "t"
