from datetime import datetime

from opencareerbazaar_shared.logging.file_sink import FileLogSink
from opencareerbazaar_shared.logging.formatter import LineFormatter
from opencareerbazaar_shared.logging.levels import LogLevel
from opencareerbazaar_shared.logging.record import LogRecord

TS = datetime(2026, 5, 30, 14, 25, 43, 83_000)


def _record(component="ingestion", domain="workew", message="scan complete", **kw):
    base = {
        "timestamp": TS,
        "level": LogLevel.INFO,
        "component": component,
        "domain": domain,
        "message": message,
        "context": {},
        "correlation_id": None,
        "exc": None,
    }
    base.update(kw)
    return LogRecord(**base)


def test_writes_to_component_domain_date_path(tmp_path):
    FileLogSink(tmp_path, LineFormatter()).emit(_record())
    path = tmp_path / "ingestion" / "workew" / "2026-05-30.log"
    assert path.exists()
    assert path.suffix == ".log"
    assert path.read_text(encoding="utf-8") == ("2026-05-30T14:25:43.083 INFO     scan complete\n")


def test_appends_subsequent_records(tmp_path):
    sink = FileLogSink(tmp_path, LineFormatter())
    sink.emit(_record(message="first"))
    sink.emit(_record(message="second"))
    lines = (tmp_path / "ingestion" / "workew" / "2026-05-30.log").read_text().splitlines()
    assert [line.split("INFO")[1].strip() for line in lines] == ["first", "second"]


def test_unsafe_segments_are_sanitized(tmp_path):
    FileLogSink(tmp_path, LineFormatter()).emit(_record(component="../etc", domain=""))
    assert (tmp_path / "etc" / "general" / "2026-05-30.log").exists()
    assert not (tmp_path.parent / "etc").exists()
