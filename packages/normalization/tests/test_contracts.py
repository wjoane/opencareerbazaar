"""NormalizedJobVersion + children validate minimal & full examples."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from opencareerbazaar_normalization import contracts, enums
from opencareerbazaar_shared import enums as shared_enums


def test_normalized_job_version_minimal_valid() -> None:
    nv = contracts.NormalizedJobVersion(
        portal_id="lever-palantir",
        external_id="abc-123",
        canonical_url="https://jobs.lever.co/palantir/abc-123",
        content_hash="sha256:deadbeef",
        normalizer_version="0.1.0",
        normalization_status=enums.NormalizationStatus.COMPLETED,
        normalized_at=datetime(2026, 5, 16, tzinfo=timezone.utc),
        title="Senior Backend Engineer",
        description_markdown="Some description.",
        source_url="https://jobs.lever.co/palantir/abc-123",
        company=contracts.NormalizedCompany(name="Palantir"),
        fingerprint_hash="sha256:cafebabe",
        fingerprint_loose="sha256:cafebabe_loose",
        extraction_metadata={"title": {"strategy": "jsonpath", "validation_status": "valid"}},
    )
    assert nv.title == "Senior Backend Engineer"
    assert nv.company.name == "Palantir"
    assert nv.partial is False
    assert nv.extraction_errors == []


def test_normalized_job_version_partial_flag_requires_errors() -> None:
    with pytest.raises(ValidationError, match="partial"):
        contracts.NormalizedJobVersion(
            portal_id="x",
            external_id="y",
            canonical_url="https://x",
            content_hash="h",
            normalizer_version="0",
            normalization_status=enums.NormalizationStatus.COMPLETED,
            normalized_at=datetime.now(tz=timezone.utc),
            title="t",
            description_markdown="d",
            source_url="https://x",
            company=contracts.NormalizedCompany(name="X"),
            fingerprint_hash="h2",
            fingerprint_loose="h3",
            extraction_metadata={},
            partial=True,
            extraction_errors=[],
        )


def test_normalized_location_anywhere_in_world() -> None:
    loc = contracts.NormalizedLocation(raw_text="Anywhere in the World", is_primary=True)
    assert loc.country_iso2 is None
    assert loc.city is None


def test_normalized_language_cefr_breakdown() -> None:
    lang = contracts.NormalizedLanguage(
        language_iso639_1="nl",
        level=shared_enums.CefrLevel.C1,
        requirement=shared_enums.LanguageRequirement.PREFERRED,
        skills_breakdown={"understand": "c1", "write": "c1", "read": "c1", "speak": "c1"},
        raw_text="Néérlandais (atout) C1",
    )
    assert lang.level == shared_enums.CefrLevel.C1
    assert lang.skills_breakdown == {"understand": "c1", "write": "c1", "read": "c1", "speak": "c1"}


def test_salary_min_must_be_le_max() -> None:
    with pytest.raises(ValidationError):
        contracts.NormalizedJobVersion(
            portal_id="x",
            external_id="y",
            canonical_url="https://x",
            content_hash="h",
            normalizer_version="0",
            normalization_status=enums.NormalizationStatus.COMPLETED,
            normalized_at=datetime.now(tz=timezone.utc),
            title="t",
            description_markdown="d",
            source_url="https://x",
            company=contracts.NormalizedCompany(name="X"),
            fingerprint_hash="h2",
            fingerprint_loose="h3",
            extraction_metadata={},
            salary_min=100_000,
            salary_max=50_000,
        )
