from opencareerbazaar_shared.logging import configure, get_logger, portal_log_scope
from opencareerbazaar_shared.logging.correlation import clear_correlation_id, set_correlation_id
from opencareerbazaar_shared.logging.levels import LogLevel

from .conftest import CollectingSink


def _configure(level="INFO", component_levels=None):
    sink = CollectingSink()
    configure(level=level, component_levels=component_levels or {}, sink=sink)
    return sink


def test_global_level_respected():
    sink = _configure(level="INFO")
    log = get_logger("ingestion", "workew")
    log.debug("dropped")
    log.info("kept")
    assert [r.message for r in sink.records] == ["kept"]


def test_component_level_overrides_global():
    sink = _configure(level="WARN", component_levels={"ingestion": "DEBUG"})
    get_logger("ingestion", "workew").debug("kept")
    get_logger("deduplication", "general").debug("dropped")
    get_logger("deduplication", "general").error("kept2")
    assert [r.message for r in sink.records] == ["kept", "kept2"]


def test_below_threshold_not_written():
    sink = _configure(level="ERROR")
    get_logger("api", "general").warn("dropped")
    assert sink.records == []


def test_context_and_component_domain_captured():
    sink = _configure(level="INFO")
    get_logger("ingestion", "remotive").info("scan", portal="remotive", count=3)
    rec = sink.records[0]
    assert (rec.component, rec.domain) == ("ingestion", "remotive")
    assert rec.context == {"portal": "remotive", "count": 3}


def test_correlation_id_attached_from_contextvar():
    sink = _configure(level="INFO")
    set_correlation_id("cid12345")
    get_logger("api", "general").info("hello")
    clear_correlation_id()
    assert sink.records[0].correlation_id == "cid12345"


def test_redaction_applied():
    sink = _configure(level="INFO")
    get_logger("api", "general").info("login", username="jdoe", password="secret")
    assert sink.records[0].context == {"username": "jdoe", "password": "***"}


def test_exception_adds_error_pair_but_no_exc_above_trace():
    sink = _configure(level="INFO")
    try:
        raise ValueError("boom")
    except ValueError as err:
        get_logger("deduplication", "general").error("dedup failed", exc=err)
    rec = sink.records[0]
    assert rec.exc is None  # gated off above TRACE
    assert rec.context["error"] == "ValueError: boom"


def test_stack_trace_carried_when_component_is_trace():
    sink = _configure(level="INFO", component_levels={"deduplication": "TRACE"})
    try:
        raise ValueError("boom")
    except ValueError as err:
        get_logger("deduplication", "general").error("dedup failed", exc=err)
    rec = sink.records[0]
    assert isinstance(rec.exc, ValueError)  # gate open at TRACE verbosity
    assert rec.context["error"] == "ValueError: boom"


def test_exc_message_with_kv_secrets_is_sanitized():
    sink = _configure(level="INFO")
    err = ValueError("upstream: token=secret123&password=hunter2")
    get_logger("api", "general").error("request failed", exc=err)
    error_text = sink.records[0].context["error"]
    assert "secret123" not in error_text
    assert "hunter2" not in error_text
    assert "token=***" in error_text
    assert "password=***" in error_text


def test_exc_message_bearer_token_is_sanitized():
    sink = _configure(level="INFO")
    err = ConnectionError("auth failed: Bearer eyJhbGciOiJIUzI1NiJ9")
    get_logger("api", "general").error("auth error", exc=err)
    assert "eyJhbGciOiJIUzI1NiJ9" not in sink.records[0].context["error"]
    assert "Bearer ***" in sink.records[0].context["error"]


def test_warn_and_fatal_levels_resolve():
    sink = _configure(level="TRACE")
    log = get_logger("api", "general")
    log.warn("w")
    log.fatal("f")
    assert [r.level for r in sink.records] == [LogLevel.WARN, LogLevel.FATAL]


def test_logger_without_domain_follows_the_portal_scope():
    sink = _configure(level="INFO")
    log = get_logger("normalization")
    log.info("before")
    with portal_log_scope("remotive"):
        log.info("inside")
        with portal_log_scope("weworkremotely"):
            log.info("nested")
        log.info("inside again")
    log.info("after")
    assert [r.domain for r in sink.records] == [
        "general",
        "remotive",
        "weworkremotely",
        "remotive",
        "general",
    ]


def test_explicit_domain_wins_over_the_portal_scope():
    sink = _configure(level="INFO")
    with portal_log_scope("remotive"):
        get_logger("ingestion", "general").info("tick")
        get_logger("ingestion", "workew").info("scan")
    assert [r.domain for r in sink.records] == ["general", "workew"]


def test_portal_scope_ends_after_an_error():
    sink = _configure(level="INFO")
    try:
        with portal_log_scope("remotive"):
            raise ValueError("boom")
    except ValueError:
        get_logger("ingestion").info("after")
    assert sink.records[0].domain == "general"
