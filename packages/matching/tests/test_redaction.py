from __future__ import annotations

from opencareerbazaar_documents import (
    ContactInfo,
    EducationEntry,
    LanguageSkill,
    ProfileData,
    WorkExperience,
)

from opencareerbazaar_matching import redact_profile

_CONTACT_IDENTIFIERS = ("name", "email", "phone", "links")


def _sample_profile() -> ProfileData:
    return ProfileData(
        contact=ContactInfo(
            name="Ada Lovelace",
            email="ada@example.com",
            phone="+44 20 7946 0000",
            location="London, UK",
            links=["https://github.com/ada"],
        ),
        summary="Analytical engine pioneer.",
        work_experience=[WorkExperience(employer="Analytical Society", title="Engineer")],
        education=[EducationEntry(institution="Home tutoring", degree="Mathematics")],
        languages=[LanguageSkill(language="English", level="native")],
        skills=["mathematics", "programming"],
    )


def test_contact_identifiers_removed() -> None:
    redacted = redact_profile(_sample_profile())

    for field in _CONTACT_IDENTIFIERS:
        assert field not in redacted["contact"]


def test_location_preserved() -> None:
    redacted = redact_profile(_sample_profile())

    assert redacted["contact"]["location"] == "London, UK"


def test_non_contact_data_equals_unredacted_dump() -> None:
    profile = _sample_profile()

    redacted = redact_profile(profile)
    full = profile.model_dump(mode="json")

    del redacted["contact"]
    del full["contact"]
    assert redacted == full


def test_handles_profile_without_contact() -> None:
    profile = ProfileData(summary="No contact block.", skills=["python"])

    redacted = redact_profile(profile)

    assert redacted["contact"] is None
    assert redacted["skills"] == ["python"]
