from opencareerbazaar_ingestion.hashing import canonical_json, compute_content_hash


def test_hash_is_stable_across_key_order() -> None:
    a = compute_content_hash({"a": 1, "b": [1, 2]})
    b = compute_content_hash({"b": [1, 2], "a": 1})
    assert a == b


def test_hash_has_sha256_prefix() -> None:
    assert compute_content_hash({"a": 1}).startswith("sha256:")


def test_hash_changes_with_content() -> None:
    a = compute_content_hash({"title": "Backend Engineer"})
    b = compute_content_hash({"title": "Frontend Engineer"})
    assert a != b


def test_canonical_json_compact() -> None:
    assert canonical_json({"b": 2, "a": 1}) == '{"a":1,"b":2}'


def test_canonical_json_handles_non_native_via_str() -> None:
    class Foo:
        def __str__(self) -> str:
            return "foo-instance"

    assert canonical_json({"x": Foo()}) == '{"x":"foo-instance"}'
