from opencareerbazaar_shared.logging.correlation import (
    clear_correlation_id,
    correlation_context,
    get_correlation_id,
    set_correlation_id,
)


def test_default_is_none():
    clear_correlation_id()
    assert get_correlation_id() is None


def test_set_and_get():
    set_correlation_id("abc123")
    assert get_correlation_id() == "abc123"
    clear_correlation_id()
    assert get_correlation_id() is None


def test_clear_with_token_restores_previous():
    set_correlation_id("outer")
    token = set_correlation_id("inner")
    assert get_correlation_id() == "inner"
    clear_correlation_id(token)
    assert get_correlation_id() == "outer"
    clear_correlation_id()


def test_context_manager_generates_short_id_and_resets():
    clear_correlation_id()
    with correlation_context() as cid:
        assert len(cid) == 8
        assert get_correlation_id() == cid
    assert get_correlation_id() is None


def test_context_manager_uses_supplied_value():
    with correlation_context("fixed-id") as cid:
        assert cid == "fixed-id"
        assert get_correlation_id() == "fixed-id"
