import pytest

from opencareerbazaar_shared.mapping import apply_field_map, extract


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


def test_join_skips_missing_parts() -> None:
    raw, paths, partial = apply_field_map(
        {"city": "Paris", "region": None, "country": "France"},
        {"location": {"join": ["city", "region", "country"], "separator": ", "}},
    )
    assert raw == {"location": "Paris, France"}
    assert paths == {"location": "<join>"}
    assert partial is False


def test_join_over_each_item_of_a_list() -> None:
    raw, _, _ = apply_field_map(
        {
            "intro": "<p>Hi</p>",
            "lists": [{"text": "A", "content": "1"}, {"text": "B", "content": "2"}],
        },
        {
            "body": {
                "join": [
                    "intro",
                    {
                        "each": "lists",
                        "join": [{"literal": "<h3>"}, "text", {"literal": "</h3>"}, "content"],
                    },
                ]
            }
        },
    )
    assert raw["body"] == "<p>Hi</p><h3>A</h3>1<h3>B</h3>2"


def test_join_writes_booleans_as_json_and_without_values_is_missing() -> None:
    raw, _, partial = apply_field_map(
        {"remote": False, "hybrid": True},
        {"mode": {"join": ["remote", "hybrid"], "separator": "/"}, "none": {"join": ["x"]}},
    )
    assert raw == {"mode": "false/true", "none": None}
    assert partial is True


def test_unknown_spec_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported field-map dict"):
        apply_field_map({}, {"a": {"glue": ["b"]}})
