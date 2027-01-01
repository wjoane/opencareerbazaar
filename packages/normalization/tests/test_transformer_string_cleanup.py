from opencareerbazaar_normalization.transformers.string_cleanup import clean_string


def test_trims_and_collapses() -> None:
    assert clean_string("  hello   world  ") == "hello world"


def test_normalizes_line_breaks() -> None:
    assert clean_string("line1\r\nline2\rline3") == "line1\nline2\nline3"


def test_strips_invisible_characters() -> None:
    assert clean_string("hi​ there﻿") == "hi there"


def test_none_passthrough() -> None:
    assert clean_string(None) is None


def test_collapses_runs_of_blank_lines() -> None:
    assert clean_string("a\n\n\n\nb") == "a\n\nb"


def test_collapses_line_and_paragraph_separators() -> None:
    # U+2028 (line sep) and U+2029 (para sep) inside a line now collapse.
    assert clean_string("a b") == "a b"
