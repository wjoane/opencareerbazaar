from __future__ import annotations

from jobfitengine_normalization.enhancement.json_parse import parse_json_object


def test_bare_object():
    assert parse_json_object('{"a": 1, "b": "x"}') == {"a": 1, "b": "x"}


def test_fenced_object():
    text = '```json\n{"seniority": "senior"}\n```'
    assert parse_json_object(text) == {"seniority": "senior"}


def test_object_embedded_in_prose():
    text = 'Sure! Here you go:\n{"remote_policy": "remote"}\nHope that helps.'
    assert parse_json_object(text) == {"remote_policy": "remote"}


def test_nested_braces_kept_intact():
    assert parse_json_object('{"a": {"b": 2}}') == {"a": {"b": 2}}


def test_garbage_returns_none():
    assert parse_json_object("not json at all") is None


def test_empty_returns_none():
    assert parse_json_object("") is None


def test_json_array_returns_none():
    # Contract is a single object; a top-level array is not accepted.
    assert parse_json_object("[1, 2, 3]") is None


def test_stray_brace_before_real_object_is_skipped():
    # A balanced-but-non-JSON span ahead of the payload must not defeat parsing;
    # the scanner falls through to the next candidate object.
    text = 'Use {placeholders} and {tokens}, then return {"seniority": "senior"}'
    assert parse_json_object(text) == {"seniority": "senior"}
