import pytest

from jobfitengine_ingestion.mapping import apply_field_map, extract


def test_extract_root() -> None:
    assert extract({"a": 1}, "$") == {"a": 1}


def test_extract_nested_dict() -> None:
    assert extract({"a": {"b": {"c": 7}}}, "a.b.c") == 7


def test_extract_list_index() -> None:
    assert extract({"items": [{"id": 1}, {"id": 2}]}, "items[1].id") == 2


def test_extract_returns_none_when_missing() -> None:
    assert extract({"a": 1}, "b.c") is None


def test_extract_returns_none_for_wrong_type() -> None:
    assert extract({"a": [1, 2]}, "a.b") is None
    assert extract({"a": {"b": 1}}, "a[0]") is None


def test_apply_field_map_literal_and_paths() -> None:
    src = {"text": "Engineer", "categories": {"location": "Remote"}}
    raw, paths, partial = apply_field_map(
        src,
        {
            "title": "text",
            "company": {"literal": "Acme"},
            "location": "categories.location",
            "missing": "does.not.exist",
        },
    )
    assert raw == {
        "title": "Engineer",
        "company": "Acme",
        "location": "Remote",
        "missing": None,
    }
    assert paths["company"] == "<literal>"
    assert paths["title"] == "text"
    assert partial is True


def test_apply_field_map_not_partial_when_all_present() -> None:
    raw, _, partial = apply_field_map({"a": 1}, {"a": "a"})
    assert raw == {"a": 1}
    assert partial is False


def test_apply_field_map_rejects_bad_spec() -> None:
    with pytest.raises(ValueError):
        apply_field_map({}, {"a": {"unsupported": 1}})
    with pytest.raises(TypeError):
        apply_field_map({}, {"a": 123})  # type: ignore[dict-item]
