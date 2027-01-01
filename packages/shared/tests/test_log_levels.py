from opencareerbazaar_shared.logging.levels import LogLevel


def test_levels_are_ordered_by_severity():
    assert LogLevel.TRACE < LogLevel.DEBUG < LogLevel.INFO
    assert LogLevel.INFO < LogLevel.WARN < LogLevel.ERROR < LogLevel.FATAL


def test_severity_values_match_loguru_scale():
    assert (LogLevel.TRACE, LogLevel.DEBUG, LogLevel.INFO) == (5, 10, 20)
    assert (LogLevel.WARN, LogLevel.ERROR, LogLevel.FATAL) == (30, 40, 50)


def test_parse_is_case_insensitive():
    assert LogLevel.parse("debug", LogLevel.INFO) is LogLevel.DEBUG
    assert LogLevel.parse(" WARN ", LogLevel.INFO) is LogLevel.WARN


def test_parse_passes_through_enum():
    assert LogLevel.parse(LogLevel.ERROR, LogLevel.INFO) is LogLevel.ERROR


def test_parse_unknown_returns_default():
    assert LogLevel.parse("nonsense", LogLevel.WARN) is LogLevel.WARN
    assert LogLevel.parse(None, LogLevel.INFO) is LogLevel.INFO
