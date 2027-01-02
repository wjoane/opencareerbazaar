from opencareerbazaar_documents import ProfileData, WorkExperience


def test_empty_profile_is_valid() -> None:
    profile = ProfileData()
    assert profile.contact is None
    assert profile.summary is None
    assert profile.work_experience == []
    assert profile.skills == []


def test_llm_shaped_payload_validates() -> None:
    profile = ProfileData.model_validate(
        {
            "contact": {
                "name": "Jane Doe",
                "email": "jane@example.com",
                "links": ["https://x.dev"],
            },
            "summary": "Senior engineer.",
            "work_experience": [
                {
                    "employer": "Acme",
                    "title": "Senior Engineer",
                    "start_date": "2020-01",
                    "end_date": None,
                    "skills": ["python"],
                }
            ],
            "education": [{"institution": "MIT", "degree": "BSc", "end_year": 2015}],
            "certifications": [{"name": "CKA", "year": 2022}],
            "languages": [{"language": "English", "level": "C2"}],
            "skills": ["python", "sql"],
        }
    )
    assert profile.contact is not None and profile.contact.name == "Jane Doe"
    assert profile.work_experience[0].end_date is None
    assert profile.education[0].end_year == 2015


def test_unknown_keys_are_ignored_not_fatal() -> None:
    profile = ProfileData.model_validate({"summary": "x", "hobbies": ["golf"]})
    assert profile.summary == "x"
    assert not hasattr(profile, "hobbies")


def test_round_trips_through_json_dict() -> None:
    original = ProfileData(summary="s", work_experience=[WorkExperience(title="Dev")])
    dumped = original.model_dump(mode="json")
    assert ProfileData.model_validate(dumped) == original
