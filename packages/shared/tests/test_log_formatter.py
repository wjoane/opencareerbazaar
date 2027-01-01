import re
from datetime import datetime

from opencareerbazaar_shared.logging.formatter import LineFormatter
from opencareerbazaar_shared.logging.levels import LogLevel
from opencareerbazaar_shared.logging.record import LogRecord

TS = datetime(2026, 5, 30, 14, 25, 43, 83_000)


def _record(**kw):
    base = {
        "timestamp": TS,
        "level": LogLevel.INFO,
        "component": "auth",
        "domain": "login",
        "message": "User login succeeded",
        "context": {},
        "correlation_id": None,
        "exc": None,
    }
    base.update(kw)
    return LogRecord(**base)


def test_basic_line_no_context_no_correlation():
    line = LineFormatter().format(_record())
    assert line == "2026-05-30T14:25:43.083 INFO     User login succeeded"


def test_correlation_in_own_bracket_before_message():
    line = LineFormatter().format(_record(correlation_id="1e6b78ee"))
    assert line == "2026-05-30T14:25:43.083 INFO     [1e6b78ee] User login succeeded"


def test_context_rendered_at_end():
    line = LineFormatter().format(
        _record(
            level=LogLevel.DEBUG,
            message="Validating login request",
            context={"username": "jdoe", "method": "password"},
        )
    )
    assert line == (
        "2026-05-30T14:25:43.083 DEBUG    Validating login request [username=jdoe, method=password]"
    )


def test_values_with_spaces_are_quoted():
    line = LineFormatter().format(_record(context={"error": "Connection timeout"}))
    assert line.endswith('[error="Connection timeout"]')


def test_level_is_padded_to_width_8():
    line = LineFormatter().format(_record(level=LogLevel.WARN, message="x", context={}))
    assert line == "2026-05-30T14:25:43.083 WARN     x"


def test_no_stack_trace_when_exc_is_none():
    line = LineFormatter().format(_record(level=LogLevel.ERROR, exc=None))
    assert "\n" not in line


def test_stack_trace_block_when_exc_present():
    try:
        raise ValueError("boom")
    except ValueError as err:
        line = LineFormatter().format(_record(level=LogLevel.ERROR, exc=err))
    head, _, tail = line.partition("\n")
    assert head == "2026-05-30T14:25:43.083 ERROR    User login succeeded"
    assert tail.startswith("Stack trace:\n")
    assert "ValueError: boom" in tail


def test_stack_trace_sanitizes_exception_secrets():
    try:
        raise ValueError("upstream: token=s3cr3t&password=hunter2")
    except ValueError as err:
        line = LineFormatter().format(_record(level=LogLevel.ERROR, exc=err))
    assert "s3cr3t" not in line
    assert "hunter2" not in line
    assert "token=***" in line
    assert "password=***" in line


def test_timestamp_format_regex():
    line = LineFormatter().format(_record(timestamp=datetime.now()))
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3} ", line)


def test_line_breaks_in_values_stay_on_one_line():
    line = LineFormatter().format(_record(context={"before": "a\r\nb\rc"}))
    assert line.endswith('[before="a\\r\\nb\\rc"]')
    assert len(line.splitlines()) == 1
