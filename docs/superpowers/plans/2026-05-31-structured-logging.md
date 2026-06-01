# Structured File Logging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add one plain-text, per-component/per-portal/per-date file logging system to the Python backend, backed by `loguru` and fronted by an in-repo `LogSink` target interface, then migrate every existing `logging.getLogger` call site onto it.

**Architecture:** `loguru` is the engine (call API, `TRACE`, `bind`, time, thread safety). A single loguru sink converts each record into our frozen `LogRecord` and hands it to the configured `LogSink`; only `FileLogSink` (writing `<LOG_DIR>/<component>/<domain>/<YYYY-MM-DD>.log`) is implemented. Levels resolve global `LOG_LEVEL` ← per-component `LOG_<COMPONENT>_LEVEL`. Stack traces are written only when the component's configured level is `TRACE` (decision B). Correlation ids flow through `contextvars`.

**Tech Stack:** Python 3.12, loguru, FastAPI/Starlette middleware, Celery signals, pytest. New runtime dependency: `loguru` in `packages/shared`.

**Reference spec:** `docs/superpowers/specs/2026-05-31-structured-logging-design.md`

---

## Conventions used by every task

- **Component** = `ingestion` | `normalization` | `deduplication` | `api`.
- **Domain** = portal `id` when a portal is in scope, else `general`.
- **Log API:** `get_logger(component, domain).info("message", key=value, ...)`; methods `trace/debug/info/warn/error/fatal`, each `*, exc=None, **context`.
- **Run shared tests fast (host venv):** `cd packages/shared && python -m pytest -q`
- **Run shared tests in Docker (authoritative):** `make test-shared`
- **Lint shared:** `make lint-shared` (ruff + pylint R + vulture, min-confidence 80 — keep imports used).
- **Commit style:** small, descriptive; one task ≈ one commit.

---

## Task 0: Create the feature branch

Per AGENTS.md version-control conventions (feature/M\<#\>-short-description; M8 is the in-flight utility-consolidation milestone, so logging is M9).

**Files:** none (git only).

The spec and plan were authored on the `feature/M8-utility-consolidation` branch as **untracked** files, intermingled with M8's own uncommitted work. The goal: land on a clean `feature/M9-structured-logging` branch off `master` with only the two logging docs committed, and M8's work preserved for later.

- [ ] **Step 1: Confirm M8 handling with the maintainer**

Run: `git status --short`
Decide (maintainer's call): finish/commit M8 first, or park it via stash. The steps below assume stash.

- [ ] **Step 2: Stash everything (M8 changes + the untracked logging docs)**

```bash
git stash push -u -m "wip: M8 utility consolidation (park for M9 logging)"
```
Expected: clean working tree.

- [ ] **Step 3: Branch off master, then restore only the logging docs**

```bash
git checkout master && git pull --ff-only
git checkout -b feature/M9-structured-logging
git checkout stash@{0} -- \
  docs/superpowers/specs/2026-05-31-structured-logging-design.md \
  docs/superpowers/plans/2026-05-31-structured-logging.md
```
Expected: the two docs present on the new branch; nothing else changed. M8 work remains in `stash@{0}` for `git stash pop` back on the M8 branch later (drop the duplicated docs there if they reappear).

- [ ] **Step 4: Commit the docs**

```bash
git add docs/superpowers/specs/2026-05-31-structured-logging-design.md docs/superpowers/plans/2026-05-31-structured-logging.md
git commit -m "docs: structured logging design spec and implementation plan"
```

---

## Task 1: Scaffold the logging package + `LogLevel`

**Files:**
- Modify: `packages/shared/pyproject.toml` (add `loguru` dependency)
- Create: `packages/shared/src/jobfitengine_shared/logging/__init__.py` (temporary minimal)
- Create: `packages/shared/src/jobfitengine_shared/logging/levels.py`
- Test: `packages/shared/tests/test_log_levels.py`

- [ ] **Step 1: Add the loguru dependency**

In `packages/shared/pyproject.toml`, change:
```toml
dependencies = [
  "rapidfuzz>=3.9.0",
]
```
to:
```toml
dependencies = [
  "rapidfuzz>=3.9.0",
  "loguru>=0.7.0",
]
```

- [ ] **Step 2: Install the new dependency**

Run (host venv for fast iteration):
```bash
pip install -e packages/shared[dev]
```
And for Docker parity later: `make dev-build` (rebuilds the image whose Dockerfile runs `pip install -e /packages/shared`).
Expected: `python -c "import loguru"` succeeds.

- [ ] **Step 3: Write the failing test**

Create `packages/shared/tests/test_log_levels.py`:
```python
from jobfitengine_shared.logging.levels import LogLevel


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
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd packages/shared && python -m pytest tests/test_log_levels.py -q`
Expected: FAIL (`ModuleNotFoundError: jobfitengine_shared.logging`).

- [ ] **Step 5: Implement `levels.py`**

Create `packages/shared/src/jobfitengine_shared/logging/levels.py`:
```python
"""The six log levels, with severities aligned to loguru's numeric scale."""

from __future__ import annotations

from enum import IntEnum


class LogLevel(IntEnum):
    TRACE = 5
    DEBUG = 10
    INFO = 20
    WARN = 30
    ERROR = 40
    FATAL = 50

    @classmethod
    def parse(cls, value: "str | LogLevel | None", default: "LogLevel") -> "LogLevel":
        """Case-insensitive parse; unknown/None falls back to ``default``."""
        if isinstance(value, LogLevel):
            return value
        try:
            return cls[str(value).strip().upper()]
        except KeyError:
            return default
```

- [ ] **Step 6: Create a temporary package `__init__.py`**

Create `packages/shared/src/jobfitengine_shared/logging/__init__.py`:
```python
"""Structured file logging (built out across the plan; final exports in the wiring task)."""

from __future__ import annotations
```

- [ ] **Step 7: Run test to verify it passes**

Run: `cd packages/shared && python -m pytest tests/test_log_levels.py -q`
Expected: PASS (5 passed).

- [ ] **Step 8: Commit**

```bash
git add packages/shared/pyproject.toml packages/shared/src/jobfitengine_shared/logging/
git add packages/shared/tests/test_log_levels.py
git commit -m "feat(logging): add LogLevel and scaffold shared logging package"
```

---

## Task 2: Correlation-id context

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/logging/correlation.py`
- Test: `packages/shared/tests/test_log_correlation.py`

- [ ] **Step 1: Write the failing test**

Create `packages/shared/tests/test_log_correlation.py`:
```python
from jobfitengine_shared.logging.correlation import (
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/shared && python -m pytest tests/test_log_correlation.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `correlation.py`**

Create `packages/shared/src/jobfitengine_shared/logging/correlation.py`:
```python
"""Per-request / per-task correlation id stored in a ContextVar."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

_correlation_id: ContextVar[str | None] = ContextVar("jfe_correlation_id", default=None)


def set_correlation_id(value: str | None) -> Token[str | None]:
    return _correlation_id.set(value)


def get_correlation_id() -> str | None:
    return _correlation_id.get()


def clear_correlation_id(token: Token[str | None] | None = None) -> None:
    if token is not None:
        _correlation_id.reset(token)
    else:
        _correlation_id.set(None)


@contextmanager
def correlation_context(value: str | None = None) -> Iterator[str]:
    cid = value or uuid.uuid4().hex[:8]
    token = _correlation_id.set(cid)
    try:
        yield cid
    finally:
        _correlation_id.reset(token)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd packages/shared && python -m pytest tests/test_log_correlation.py -q`
Expected: PASS (5 passed).

- [ ] **Step 5: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/logging/correlation.py packages/shared/tests/test_log_correlation.py
git commit -m "feat(logging): add contextvar-based correlation id"
```

---

## Task 3: Secret redaction

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/logging/redaction.py`
- Test: `packages/shared/tests/test_log_redaction.py`

- [ ] **Step 1: Write the failing test**

Create `packages/shared/tests/test_log_redaction.py`:
```python
from jobfitengine_shared.logging.redaction import redact


def test_sensitive_keys_are_masked_case_insensitively():
    out = redact({"username": "jdoe", "Password": "hunter2", "API_KEY": "x"})
    assert out == {"username": "jdoe", "Password": "***", "API_KEY": "***"}


def test_non_sensitive_values_pass_through():
    assert redact({"portal": "workew", "count": 3}) == {"portal": "workew", "count": 3}


def test_returns_new_mapping():
    src = {"token": "abc"}
    out = redact(src)
    assert out == {"token": "***"}
    assert src == {"token": "abc"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/shared && python -m pytest tests/test_log_redaction.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `redaction.py`**

Create `packages/shared/src/jobfitengine_shared/logging/redaction.py`:
```python
"""Key-based redaction so secrets never reach a log line."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_SENSITIVE: frozenset[str] = frozenset(
    {
        "password", "passwd", "pwd", "secret", "token", "access_token",
        "refresh_token", "api_key", "apikey", "authorization", "auth",
        "credential", "credentials", "private_key", "cookie", "session", "ssn",
    }
)

_MASK = "***"


def redact(context: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy with values of sensitive-named keys replaced by ``***``."""
    return {key: (_MASK if key.lower() in _SENSITIVE else value) for key, value in context.items()}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd packages/shared && python -m pytest tests/test_log_redaction.py -q`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/logging/redaction.py packages/shared/tests/test_log_redaction.py
git commit -m "feat(logging): add key-based secret redaction"
```

---

## Task 4: `LogRecord` + `LineFormatter`

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/logging/record.py`
- Create: `packages/shared/src/jobfitengine_shared/logging/formatter.py`
- Test: `packages/shared/tests/test_log_formatter.py`

- [ ] **Step 1: Write the failing test**

Create `packages/shared/tests/test_log_formatter.py`:
```python
import re
from datetime import datetime

from jobfitengine_shared.logging.formatter import LineFormatter
from jobfitengine_shared.logging.levels import LogLevel
from jobfitengine_shared.logging.record import LogRecord

TS = datetime(2026, 5, 30, 14, 25, 43, 83_000)


def _record(**kw):
    base = dict(
        timestamp=TS, level=LogLevel.INFO, component="auth", domain="login",
        message="User login succeeded", context={}, correlation_id=None, exc=None,
    )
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
        _record(level=LogLevel.DEBUG, message="Validating login request",
                context={"username": "jdoe", "method": "password"})
    )
    assert line == (
        "2026-05-30T14:25:43.083 DEBUG    Validating login request "
        "[username=jdoe, method=password]"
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


def test_timestamp_format_regex():
    line = LineFormatter().format(_record(timestamp=datetime.now()))
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3} ", line)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/shared && python -m pytest tests/test_log_formatter.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `record.py`**

Create `packages/shared/src/jobfitengine_shared/logging/record.py`:
```python
"""The structured event every LogSink consumes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .levels import LogLevel


@dataclass(frozen=True, slots=True)
class LogRecord:
    timestamp: datetime
    level: LogLevel
    component: str
    domain: str
    message: str
    context: Mapping[str, Any]
    correlation_id: str | None
    exc: BaseException | None
```

- [ ] **Step 4: Implement `formatter.py`**

Create `packages/shared/src/jobfitengine_shared/logging/formatter.py`:
```python
"""Render a LogRecord as one plain-text line (+ a Stack trace block when exc is set)."""

from __future__ import annotations

import traceback
from typing import Any

from .record import LogRecord

_QUOTE_CHARS = frozenset(' ,]="')


def _render_value(value: Any) -> str:
    text = str(value)
    if "\n" in text or any(char in _QUOTE_CHARS for char in text):
        text = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{text}"'
    return text


def _render_context(context: Any) -> str:
    if not context:
        return ""
    body = ", ".join(f"{key}={_render_value(value)}" for key, value in context.items())
    return f" [{body}]"


class LineFormatter:
    """Produces the documented single-line format; multi-line only for stack traces."""

    def format(self, record: LogRecord) -> str:
        millis = record.timestamp.microsecond // 1000
        timestamp = record.timestamp.strftime("%Y-%m-%dT%H:%M:%S.") + f"{millis:03d}"
        correlation = f"[{record.correlation_id}] " if record.correlation_id else ""
        line = (
            f"{timestamp} {record.level.name:<8} "
            f"{correlation}{record.message}{_render_context(record.context)}"
        )
        if record.exc is not None:
            tb = "".join(
                traceback.format_exception(type(record.exc), record.exc, record.exc.__traceback__)
            )
            line = f"{line}\nStack trace:\n{tb.rstrip(chr(10))}"
        return line
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd packages/shared && python -m pytest tests/test_log_formatter.py -q`
Expected: PASS (8 passed).

- [ ] **Step 6: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/logging/record.py
git add packages/shared/src/jobfitengine_shared/logging/formatter.py
git add packages/shared/tests/test_log_formatter.py
git commit -m "feat(logging): add LogRecord and plain-text LineFormatter"
```

---

## Task 5: `LogSink` interface + `FileLogSink`

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/logging/sink.py`
- Create: `packages/shared/src/jobfitengine_shared/logging/file_sink.py`
- Test: `packages/shared/tests/test_log_file_sink.py`

- [ ] **Step 1: Write the failing test**

Create `packages/shared/tests/test_log_file_sink.py`:
```python
from datetime import datetime

from jobfitengine_shared.logging.file_sink import FileLogSink
from jobfitengine_shared.logging.formatter import LineFormatter
from jobfitengine_shared.logging.levels import LogLevel
from jobfitengine_shared.logging.record import LogRecord

TS = datetime(2026, 5, 30, 14, 25, 43, 83_000)


def _record(component="ingestion", domain="workew", message="scan complete", **kw):
    base = dict(
        timestamp=TS, level=LogLevel.INFO, component=component, domain=domain,
        message=message, context={}, correlation_id=None, exc=None,
    )
    base.update(kw)
    return LogRecord(**base)


def test_writes_to_component_domain_date_path(tmp_path):
    FileLogSink(tmp_path, LineFormatter()).emit(_record())
    path = tmp_path / "ingestion" / "workew" / "2026-05-30.log"
    assert path.exists()
    assert path.suffix == ".log"
    assert path.read_text(encoding="utf-8") == (
        "2026-05-30T14:25:43.083 INFO     scan complete\n"
    )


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/shared && python -m pytest tests/test_log_file_sink.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `sink.py`**

Create `packages/shared/src/jobfitengine_shared/logging/sink.py`:
```python
"""The swappable target interface. Only FileLogSink is implemented today."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .record import LogRecord


class LogSink(ABC):
    """A destination for log records (filesystem, terminal, remote, bucket, ...)."""

    @abstractmethod
    def emit(self, record: LogRecord) -> None:
        """Write one record to the target."""

    def close(self) -> None:
        """Release any held resources. Default: nothing to release."""
```

- [ ] **Step 4: Implement `file_sink.py`**

Create `packages/shared/src/jobfitengine_shared/logging/file_sink.py`:
```python
"""Filesystem sink: <root>/<component>/<domain>/<YYYY-MM-DD>.log."""

from __future__ import annotations

import re
import threading
from pathlib import Path

from .formatter import LineFormatter
from .record import LogRecord
from .sink import LogSink

_UNSAFE = re.compile(r"[^a-z0-9._-]+")


def _segment(value: str) -> str:
    cleaned = _UNSAFE.sub("-", value.strip().lower()).strip("-.")
    return cleaned or "general"


class FileLogSink(LogSink):
    """Append-writes one formatted line per record; creates directories on demand."""

    def __init__(self, root: Path | str, formatter: LineFormatter) -> None:
        self._root = Path(root)
        self._formatter = formatter
        self._lock = threading.Lock()

    def emit(self, record: LogRecord) -> None:
        path = (
            self._root
            / _segment(record.component)
            / _segment(record.domain)
            / f"{record.timestamp:%Y-%m-%d}.log"
        )
        line = self._formatter.format(record)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd packages/shared && python -m pytest tests/test_log_file_sink.py -q`
Expected: PASS (3 passed).

- [ ] **Step 6: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/logging/sink.py
git add packages/shared/src/jobfitengine_shared/logging/file_sink.py
git add packages/shared/tests/test_log_file_sink.py
git commit -m "feat(logging): add LogSink interface and FileLogSink"
```

---

## Task 6: Engine (configure / level resolution / loguru bridge) + `Logger`

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/logging/engine.py`
- Create: `packages/shared/src/jobfitengine_shared/logging/logger.py`
- Test: `packages/shared/tests/test_logger.py`
- Test: `packages/shared/tests/test_log_config_env.py`
- Test helper: `packages/shared/tests/conftest.py` (extend if present)

- [ ] **Step 1: Write the failing tests**

Create `packages/shared/tests/conftest.py` additions (or new file) with a collecting sink + reset fixture:
```python
import pytest

from jobfitengine_shared.logging.record import LogRecord
from jobfitengine_shared.logging.sink import LogSink


class CollectingSink(LogSink):
    def __init__(self):
        self.records: list[LogRecord] = []

    def emit(self, record: LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def collecting_sink():
    return CollectingSink()
```

Create `packages/shared/tests/test_logger.py`:
```python
from jobfitengine_shared.logging import configure, get_logger
from jobfitengine_shared.logging.correlation import clear_correlation_id, set_correlation_id
from jobfitengine_shared.logging.levels import LogLevel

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


def test_warn_and_fatal_levels_resolve():
    sink = _configure(level="TRACE")
    log = get_logger("api", "general")
    log.warn("w")
    log.fatal("f")
    assert [r.level for r in sink.records] == [LogLevel.WARN, LogLevel.FATAL]
```

Create `packages/shared/tests/test_log_config_env.py`:
```python
from pathlib import Path

from jobfitengine_shared.logging.engine import (
    LoggingConfig,
    component_levels_from_env,
    configure_from_env,
)
from jobfitengine_shared.logging.levels import LogLevel


def test_component_levels_from_env_parses_per_component():
    env = {"LOG_LEVEL": "INFO", "LOG_INGESTION_LEVEL": "DEBUG", "LOG_API_LEVEL": "warn"}
    levels = component_levels_from_env(env)
    assert levels == {"ingestion": "DEBUG", "api": "warn"}


def test_legacy_api_log_level_is_ignored():
    assert component_levels_from_env({"API_LOG_LEVEL": "info"}) == {}


def test_configure_from_env_defaults(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith("LOG_"):
            monkeypatch.delenv(key, raising=False)
    configure_from_env({})
    cfg = LoggingConfig()
    assert cfg.level is LogLevel.INFO and cfg.log_dir == Path("logs")


def test_resolve_prefers_component_then_global():
    cfg = LoggingConfig(LogLevel.WARN, {"ingestion": LogLevel.DEBUG}, Path("logs"))
    assert cfg.resolve("ingestion") is LogLevel.DEBUG
    assert cfg.resolve("api") is LogLevel.WARN
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/shared && python -m pytest tests/test_logger.py tests/test_log_config_env.py -q`
Expected: FAIL (`ImportError`/`ModuleNotFoundError`).

- [ ] **Step 3: Implement `engine.py`**

Create `packages/shared/src/jobfitengine_shared/logging/engine.py`:
```python
"""Process-wide configuration and the loguru -> LogSink bridge."""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger as _loguru

from .file_sink import FileLogSink
from .formatter import LineFormatter
from .levels import LogLevel
from .record import LogRecord
from .sink import LogSink

_LEVEL_VAR = re.compile(r"^LOG_([A-Z0-9]+)_LEVEL$")


@dataclass(frozen=True)
class LoggingConfig:
    level: LogLevel = LogLevel.INFO
    component_levels: Mapping[str, LogLevel] = field(default_factory=dict)
    log_dir: Path = field(default_factory=lambda: Path("logs"))

    def resolve(self, component: str) -> LogLevel:
        return self.component_levels.get(component, self.level)


_lock = threading.Lock()
_config = LoggingConfig()
_sink: LogSink = FileLogSink(_config.log_dir, LineFormatter())
_configured = False


def component_levels_from_env(env: Mapping[str, str]) -> dict[str, str]:
    """Extract {component: level-string} from LOG_<COMPONENT>_LEVEL vars."""
    out: dict[str, str] = {}
    for key, value in env.items():
        match = _LEVEL_VAR.match(key)
        if match is not None:
            out[match.group(1).lower()] = value
    return out


def _ensure_levels() -> None:
    for name, severity in (("WARN", LogLevel.WARN.value), ("FATAL", LogLevel.FATAL.value)):
        try:
            _loguru.level(name)
        except ValueError:
            _loguru.level(name, no=severity)


def _filter(record: dict) -> bool:
    component = record["extra"].get("component", "general")
    return record["level"].no >= int(_config.resolve(component))


def _bridge(message) -> None:
    record = message.record
    extra = record["extra"]
    component = extra.get("component", "general")
    exc = extra.get("exc") if _config.resolve(component) is LogLevel.TRACE else None
    _sink.emit(
        LogRecord(
            timestamp=record["time"],
            level=LogLevel[record["level"].name],
            component=component,
            domain=extra.get("domain", "general"),
            message=record["message"],
            context=extra.get("context") or {},
            correlation_id=extra.get("correlationId"),
            exc=exc,
        )
    )


def configure(
    *,
    level: str | LogLevel = "INFO",
    component_levels: Mapping[str, str | LogLevel] | None = None,
    log_dir: str | Path = "logs",
    sink: LogSink | None = None,
) -> None:
    """Install the logging pipeline. Safe to call repeatedly (replaces handlers)."""
    global _config, _sink, _configured
    with _lock:
        _ensure_levels()
        global_level = LogLevel.parse(level, LogLevel.INFO)
        resolved = {
            comp: LogLevel.parse(value, global_level)
            for comp, value in (component_levels or {}).items()
        }
        _config = LoggingConfig(global_level, resolved, Path(log_dir))
        _sink = sink if sink is not None else FileLogSink(_config.log_dir, LineFormatter())
        _loguru.remove()
        _loguru.add(_bridge, level="TRACE", format="{message}", filter=_filter, catch=True)
        _configured = True


def configure_from_env(env: Mapping[str, str] | None = None) -> None:
    resolved_env = os.environ if env is None else env
    configure(
        level=resolved_env.get("LOG_LEVEL", "INFO"),
        component_levels=component_levels_from_env(resolved_env),
        log_dir=resolved_env.get("LOG_DIR", "logs"),
    )


def ensure_configured() -> None:
    """Lazily apply env-based config the first time anything logs without explicit setup."""
    if not _configured:
        configure_from_env()
```

- [ ] **Step 4: Implement `logger.py`**

Create `packages/shared/src/jobfitengine_shared/logging/logger.py`:
```python
"""The ergonomic facade returned by get_logger(component, domain)."""

from __future__ import annotations

from typing import Any

from loguru import logger as _loguru

from .correlation import get_correlation_id
from .engine import ensure_configured
from .levels import LogLevel
from .redaction import redact


class Logger:
    """Bound to one (component, domain). Cheap to create; get another for a new domain."""

    __slots__ = ("_log",)

    def __init__(self, component: str, domain: str) -> None:
        self._log = _loguru.bind(component=component, domain=domain)

    def _emit(
        self, level: LogLevel, message: str, exc: BaseException | None, context: dict[str, Any]
    ) -> None:
        ensure_configured()
        ctx = redact(context)
        if exc is not None:
            ctx["error"] = f"{type(exc).__name__}: {exc}"
        self._log.bind(
            correlationId=get_correlation_id(), context=ctx, exc=exc
        ).log(level.name, message)

    def trace(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.TRACE, message, exc, context)

    def debug(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.DEBUG, message, exc, context)

    def info(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.INFO, message, exc, context)

    def warn(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.WARN, message, exc, context)

    def error(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.ERROR, message, exc, context)

    def fatal(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.FATAL, message, exc, context)


def get_logger(component: str, domain: str = "general") -> Logger:
    return Logger(component, domain)
```

- [ ] **Step 5: Update the package `__init__.py` to export the public API**

Replace `packages/shared/src/jobfitengine_shared/logging/__init__.py` with:
```python
"""Structured plain-text file logging for the jobfitengine backend.

Typical use::

    from jobfitengine_shared.logging import get_logger
    log = get_logger("ingestion", "workew")
    log.info("scan complete", jobs=42)
"""

from __future__ import annotations

from .correlation import (
    clear_correlation_id,
    correlation_context,
    get_correlation_id,
    set_correlation_id,
)
from .engine import (
    LoggingConfig,
    component_levels_from_env,
    configure,
    configure_from_env,
)
from .file_sink import FileLogSink
from .formatter import LineFormatter
from .levels import LogLevel
from .logger import Logger, get_logger
from .record import LogRecord
from .sink import LogSink

__all__ = [
    "Logger",
    "get_logger",
    "configure",
    "configure_from_env",
    "component_levels_from_env",
    "LoggingConfig",
    "LogLevel",
    "LogSink",
    "FileLogSink",
    "LineFormatter",
    "LogRecord",
    "set_correlation_id",
    "get_correlation_id",
    "clear_correlation_id",
    "correlation_context",
]
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd packages/shared && python -m pytest tests/test_logger.py tests/test_log_config_env.py -q`
Expected: PASS. If a prior test left loguru configured, the per-test `configure(...)` call resets it — confirm all green.

- [ ] **Step 7: Run the whole shared suite**

Run: `cd packages/shared && python -m pytest -q`
Expected: PASS (all logging tests + existing fuzzy/text tests).

- [ ] **Step 8: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/logging/engine.py
git add packages/shared/src/jobfitengine_shared/logging/logger.py
git add packages/shared/src/jobfitengine_shared/logging/__init__.py
git add packages/shared/tests/test_logger.py packages/shared/tests/test_log_config_env.py packages/shared/tests/conftest.py
git commit -m "feat(logging): add engine, level resolution, loguru bridge, and Logger facade"
```

---

## Task 7: Lint the new package and document it

**Files:**
- Modify: `packages/shared/README.md`
- Modify: `docs/components/shared/README.md`

- [ ] **Step 1: Run lint and fix findings**

Run: `make lint-shared`
Expected: ruff clean, pylint R clean, vulture clean (min-confidence 80). Fix any unused imports or refactor (R) findings. If vulture flags a genuinely-unused public symbol, leave it (it becomes used after wiring/migration) — vulture at confidence 80 reports only unused imports, not unused functions.

- [ ] **Step 2: Add the Logging section to `packages/shared/README.md`**

Append:
```markdown
### `jobfitengine_shared.logging` (loguru)

Structured plain-text file logging. One line per event at
`<LOG_DIR>/<component>/<domain>/<YYYY-MM-DD>.log`.

```python
from jobfitengine_shared.logging import get_logger
log = get_logger("ingestion", "workew")   # domain = portal id, or "general"
log.info("scan complete", jobs=42)
log.error("scrape failed", exc=err)        # one-line error="..."; traceback only at TRACE verbosity
```

- Levels: `trace/debug/info/warn/error/fatal`.
- Config (env): `LOG_LEVEL` global; `LOG_<COMPONENT>_LEVEL` per component
  (`LOG_INGESTION_LEVEL`, `LOG_NORMALIZATION_LEVEL`, `LOG_DEDUPLICATION_LEVEL`,
  `LOG_API_LEVEL`); `LOG_DIR` root. Or `configure(level=..., component_levels=..., log_dir=...)`.
- Targets are pluggable via the `LogSink` interface; only `FileLogSink` ships today.
- Correlation id: set via the API middleware / Celery hook, rendered in its own bracket.
- Secrets (password/token/api_key/...) are redacted by key.
```

Also update the dependency-position note to add: "carries `rapidfuzz` and `loguru` for the repo".

- [ ] **Step 3: Note the logging module in `docs/components/shared/README.md`**

Under "Responsibilities", add a bullet:
```markdown
- One structured file logger (`jobfitengine_shared.logging`): loguru-backed,
  plain-text, per-component/portal/date files, env-configured levels, `LogSink`
  target interface (file only today). See the ADR
  `docs/decisions/0002-structured-plain-text-logging.md`.
```

- [ ] **Step 4: Commit**

```bash
git add packages/shared/README.md docs/components/shared/README.md
git commit -m "docs(logging): document the shared logging module"
```

---

## Task 8: API settings + logging setup helper

**Files:**
- Modify: `apps/api/app/core/config.py`
- Create: `apps/api/app/core/logging_setup.py`
- Test: `apps/api/tests/test_logging_setup.py`

- [ ] **Step 1: Write the failing test**

Create `apps/api/tests/test_logging_setup.py`:
```python
from app.core.logging_setup import setup_logging
from jobfitengine_shared.logging import get_logger


def test_setup_logging_writes_to_configured_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DEDUPLICATION_LEVEL", "DEBUG")
    setup_logging(log_dir=tmp_path, level="INFO")
    get_logger("deduplication", "general").debug("hi")
    assert (tmp_path / "deduplication" / "general").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test-api` (or `cd apps/api && python -m pytest tests/test_logging_setup.py -q`)
Expected: FAIL (`ModuleNotFoundError: app.core.logging_setup`).

- [ ] **Step 3: Add settings fields**

In `apps/api/app/core/config.py`, add inside `Settings` (after `cors_allowed_origins` block):
```python
    # Logging
    log_level: str = "INFO"
    log_dir: str = "/var/log/jobfitengine"
```

- [ ] **Step 4: Implement `logging_setup.py`**

Create `apps/api/app/core/logging_setup.py`:
```python
"""Wire the shared logger from application settings + per-component env vars."""

from __future__ import annotations

import os
from pathlib import Path

from jobfitengine_shared.logging import component_levels_from_env, configure

from app.core.config import settings


def setup_logging(*, level: str | None = None, log_dir: str | Path | None = None) -> None:
    configure(
        level=level or settings.log_level,
        component_levels=component_levels_from_env(os.environ),
        log_dir=log_dir or settings.log_dir,
    )
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd apps/api && python -m pytest tests/test_logging_setup.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/core/config.py apps/api/app/core/logging_setup.py apps/api/tests/test_logging_setup.py
git commit -m "feat(api): add log settings and setup_logging helper"
```

---

## Task 9: API correlation-id middleware + startup wiring

**Files:**
- Create: `apps/api/app/core/correlation_middleware.py`
- Modify: `apps/api/app/main.py`
- Test: `apps/api/tests/test_correlation_middleware.py`

- [ ] **Step 1: Write the failing test**

Create `apps/api/tests/test_correlation_middleware.py`:
```python
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_response_has_correlation_header():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Correlation-ID")


def test_inbound_correlation_id_is_echoed():
    resp = client.get("/health", headers={"X-Correlation-ID": "abc123"})
    assert resp.headers.get("X-Correlation-ID") == "abc123"
```

(If `/health` is unavailable in the test client, use the existing health-route test's pattern/path.)

- [ ] **Step 2: Run test to verify it fails**

Run: `cd apps/api && python -m pytest tests/test_correlation_middleware.py -q`
Expected: FAIL (no `X-Correlation-ID` header).

- [ ] **Step 3: Implement the middleware**

Create `apps/api/app/core/correlation_middleware.py`:
```python
"""Set a per-request correlation id (header or generated) for the duration of the request."""

from __future__ import annotations

import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from jobfitengine_shared.logging import clear_correlation_id, set_correlation_id

_HEADER = "X-Correlation-ID"


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        cid = (
            request.headers.get(_HEADER)
            or request.headers.get("X-Request-ID")
            or uuid.uuid4().hex[:8]
        )
        token = set_correlation_id(cid)
        try:
            response = await call_next(request)
            response.headers[_HEADER] = cid
            return response
        finally:
            clear_correlation_id(token)
```

- [ ] **Step 4: Wire middleware + logging into `main.py`**

In `apps/api/app/main.py`, add imports and wiring. After the existing imports:
```python
from app.core.correlation_middleware import CorrelationIdMiddleware
from app.core.logging_setup import setup_logging
```
Immediately after `settings` import usage / before creating routes, call setup and add the middleware (add the correlation middleware so it runs outermost — add it after CORS):
```python
setup_logging()

app.add_middleware(CorrelationIdMiddleware)
```
Place `app.add_middleware(CorrelationIdMiddleware)` right after the existing `app.add_middleware(CORSMiddleware, ...)` block.

- [ ] **Step 5: Run test to verify it passes**

Run: `cd apps/api && python -m pytest tests/test_correlation_middleware.py -q`
Expected: PASS (2 passed).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/core/correlation_middleware.py apps/api/app/main.py apps/api/tests/test_correlation_middleware.py
git commit -m "feat(api): correlation-id middleware and logging startup"
```

---

## Task 10: Celery logging + per-task correlation

**Files:**
- Modify: `apps/api/app/workers/celery_app.py`
- Test: `apps/api/tests/test_celery_logging_signals.py`

- [ ] **Step 1: Write the failing test**

Create `apps/api/tests/test_celery_logging_signals.py`:
```python
from app.workers.celery_app import on_task_prerun, on_task_postrun
from jobfitengine_shared.logging import get_correlation_id


def test_prerun_sets_short_correlation_id():
    on_task_prerun(task_id="abcdef0123456789")
    assert get_correlation_id() == "abcdef01"
    on_task_postrun()
    assert get_correlation_id() is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd apps/api && python -m pytest tests/test_celery_logging_signals.py -q`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Add signals to `celery_app.py`**

Append to `apps/api/app/workers/celery_app.py`:
```python
from celery.signals import task_postrun, task_prerun, worker_process_init

from jobfitengine_shared.logging import clear_correlation_id, set_correlation_id

from app.core.logging_setup import setup_logging


@worker_process_init.connect
def _configure_worker_logging(**_kwargs) -> None:
    setup_logging()


@task_prerun.connect
def on_task_prerun(task_id: str | None = None, **_kwargs) -> None:
    set_correlation_id(task_id[:8] if task_id else None)


@task_postrun.connect
def on_task_postrun(**_kwargs) -> None:
    clear_correlation_id()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd apps/api && python -m pytest tests/test_celery_logging_signals.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/workers/celery_app.py apps/api/tests/test_celery_logging_signals.py
git commit -m "feat(worker): configure logging and per-task correlation id"
```

---

## Task 11: Migrate the ingestion package (7 files)

**Transformation recipe (apply per file):**
1. Replace `import logging` with `from jobfitengine_shared.logging import get_logger`.
2. Replace `logger = logging.getLogger(__name__)` with `logger = get_logger("ingestion", "general")` **unless** the file has a portal id in scope at the call site (see per-file notes).
3. Rewrite each call: `logger.warning("text: %s", x)` → `logger.warn("text", detail=x)`; `extra={...}` keys become kwargs; an exception becomes `exc=<exc>`.
4. If a module defines `logger` but has **no** call sites, remove the unused `import logging` + `logger = ...` lines entirely (dead code).

**Files & exact changes:**

- [ ] **Step 1: `playwright_runtime.py`** — has one call. domain `general` (cross-portal runtime).
  - `import logging` → `from jobfitengine_shared.logging import get_logger`
  - `logger = logging.getLogger(__name__)` → `logger = get_logger("ingestion", "general")`
  - Line 187 `logger.warning("playwright cleanup failed: %s", exc)` → `logger.warn("playwright cleanup failed", exc=exc)`

- [ ] **Step 2: `pipeline.py`** — portal in scope (`portal.id`). Keep a module logger for general, but at line 174 emit with the portal domain.
  - `import logging` → `from jobfitengine_shared.logging import get_logger`
  - `logger = logging.getLogger(__name__)` → `logger = get_logger("ingestion", "general")`
  - Replace the `logger.warning("scrape failed", extra={...})` block (lines 174-182) with:
    ```python
    get_logger("ingestion", portal.id).warn(
        "scrape failed",
        external_id=listing.external_id,
        run_id=run.run_id,
        error=str(exc),
    )
    ```

- [ ] **Step 3: `crawler_policy.py`** — host in scope (per-portal fetch). domain `general` (portal id not threaded here; host is context).
  - imports/logger as recipe (domain `general`).
  - Line 161 `logger.warning("robots.txt fetch failed for %s: %s", host, exc)` → `logger.warn("robots.txt fetch failed", host=host, exc=exc)`
  - Line 169 `logger.warning("robots.txt parse failed for %s: %s", host, exc)` → `logger.warn("robots.txt parse failed", host=host, exc=exc)`

- [ ] **Step 4: `scrapers/html.py`** — one debug call. domain `general`.
  - imports/logger as recipe.
  - Line 75 `logger.debug("ld+json parse failed: %s", exc)` → `logger.debug("ld+json parse failed", exc=exc)`

- [ ] **Step 5: Remove dead loggers in `discovery/listing_browser.py`, `scrapers/page_fetcher.py`, `scrapers/playwright_driver.py`**

These three define a module `logger` with no call sites. Verify, then remove the dead lines.
Run per file: `grep -nE "logger\\.|log\\." packages/ingestion/src/jobfitengine_ingestion/discovery/listing_browser.py`
Expected: no matches → delete `import logging` and `logger = logging.getLogger(__name__)` from each of the three files.

- [ ] **Step 6: Verify no stdlib logging remains in ingestion**

Run:
```bash
grep -rnE "import logging|getLogger" packages/ingestion/src
```
Expected: no matches.

- [ ] **Step 7: Run ingestion tests**

Run: `make test-ingestion`
Expected: PASS (no test asserts on log output; behavior unchanged).

- [ ] **Step 8: Commit**

```bash
git add packages/ingestion/src
git commit -m "refactor(ingestion): migrate to jobfitengine_shared.logging"
```

---

## Task 12: Migrate apps/api workers + services (5 files)

**Files & exact changes** (recipe from Task 11; component per file):

- [ ] **Step 1: `workers/ingestion_tasks.py`** — component `ingestion`. Dispatch tasks are cross-portal (`general`); per-portal tasks pass `portal_id`.
  - `import logging` → `from jobfitengine_shared.logging import get_logger`
  - `logger = logging.getLogger(__name__)` → `logger = get_logger("ingestion", "general")`
  - Lines 67-70 →
    ```python
    logger.warn(
        "dispatch_due_portal_scans: portals config not found, skipping",
        portals_config_path=config_path,
    )
    ```
  - Lines 85-86 →
    ```python
    logger.info("dispatch_due_portal_scans", due_count=len(due), dispatched=len(dispatched))
    ```
  - In the per-portal task bodies (`run_portal_full_discovery` etc.), when adding logs, use `get_logger("ingestion", portal_id)`. (No existing calls there; none required now.)

- [ ] **Step 2: `workers/normalization_tasks.py`** — component `normalization`, domain `general`.
  - `import logging` → `from jobfitengine_shared.logging import get_logger`
  - `log = logging.getLogger(__name__)` → `log = get_logger("normalization", "general")`
  - Lines 129-132 (`log.exception("normalization failed", extra={...})`) →
    ```python
    log.error("normalization failed", normalizer_job_id=str(job_uid), exc=exc)
    ```
    (`exc` is already bound by `except Exception as exc:` at line 128. Traceback prints only when `LOG_NORMALIZATION_LEVEL=TRACE`.)
  - Lines 151-154 (`log.warning("dedup enqueue failed...", extra={...})`) →
    ```python
    log.warn(
        "dedup enqueue failed; DedupJob outbox will be drained by retry scan",
        version_id=dedup_version_id,
    )
    ```

- [ ] **Step 3: `workers/dedup_tasks.py`** — component `deduplication`, domain `general`.
  - `import logging` → `from jobfitengine_shared.logging import get_logger`
  - `log = logging.getLogger(__name__)` → `log = get_logger("deduplication", "general")`
  - Lines 45-49: change `except Exception:` to `except Exception as exc:` and replace `log.exception(...)`:
    ```python
    except Exception as exc:
        log.error(
            "failed to record dedup failure in outbox",
            job_version_id=str(version_uid),
            exc=exc,
        )
    ```
  - Lines 65-68 (`log.exception("deduplication failed", extra={...})`, `exc` already bound) →
    ```python
    log.error("deduplication failed", job_version_id=job_version_id, exc=exc)
    ```

- [ ] **Step 4: Remove dead loggers in `services/ingestion/scrape_worker.py` and `services/ingestion/discovery_run.py`**

Both define a module `logger` with no call sites. Verify and remove.
Run: `grep -nE "logger\\.|log\\." apps/api/app/services/ingestion/scrape_worker.py apps/api/app/services/ingestion/discovery_run.py`
Expected: no matches → delete `import logging` and `logger = logging.getLogger(__name__)` from both.

- [ ] **Step 5: Verify + test**

Run:
```bash
grep -rnE "import logging|getLogger" apps/api/app/workers apps/api/app/services
make test-api
```
Expected: no grep matches; tests PASS.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/workers apps/api/app/services
git commit -m "refactor(api): migrate workers and services to shared logging"
```

---

## Task 13: Migrate demo scripts (6 files)

The demo scripts expose a `--log-level` CLI flag; map it to `configure(level=...)`. Portal id is in scope in the ingestion demos → use it as domain; normalization/dedup demos keep `general` and pass `portal` as context.

- [ ] **Step 1: `apps/api/app/scripts/_demo_utils.py`** (shared by the api demos)
  - Replace `import logging` with `from jobfitengine_shared.logging import configure`.
  - Replace `configure_logging` body:
    ```python
    def configure_logging(args: argparse.Namespace) -> None:
        configure(level=args.log_level)
    ```

- [ ] **Step 2: `apps/api/app/scripts/ingest_demo.py`** — component `ingestion`, portal domain where `portal.id` is in scope.
  - `import logging` → `from jobfitengine_shared.logging import get_logger`
  - `log = logging.getLogger(__name__)` → `log = get_logger("ingestion", "general")`
  - Per-portal lines use `get_logger("ingestion", portal.id)`:
    - Line 171 `log.info("Running %s ingestion for portal=%s", args.mode, portal.id)` →
      `get_logger("ingestion", portal.id).info("running ingestion", mode=args.mode)`
    - Lines 176-177 `log.info("portal=%s enqueued=%d completed=%d failed=%d", ...)` →
      `get_logger("ingestion", portal.id).info("portal run complete", enqueued=..., completed=..., failed=...)` (keep the same numeric args as kwargs)
    - Line 179 `log.error("portal=%s aborted: %s", portal.id, result.get("error"))` →
      `get_logger("ingestion", portal.id).error("portal aborted", error=result.get("error"))`
  - Cross-portal lines stay on `log` (general): lines 152, 157, 194, 197 — convert `%s` args to kwargs (e.g. line 152 `log.error("Unknown portal id(s): %s", ...)` → `log.error("unknown portal ids", ids=", ".join(sorted(unknown)))`).

- [ ] **Step 3: `apps/api/app/scripts/normalize_demo.py`** — component `normalization`, domain `general` (portal as context).
  - imports/logger as recipe (`get_logger("normalization", "general")`).
  - Line 138 `log.exception(...)` → `log.error(..., exc=exc)` (ensure the surrounding `except ... as exc`).
  - Other `log.info/error` calls: convert `%s` args to kwargs; where a portal is in scope, add `portal=<id>` as a kwarg.

- [ ] **Step 4: `apps/api/app/scripts/dedup_demo.py`** — component `deduplication`, domain `general`.
  - imports/logger as recipe (`get_logger("deduplication", "general")`).
  - Convert the `log.error/info` `%s` calls (lines 170, 177, 187, 207) to kwargs.

- [ ] **Step 5: `scripts/run_ingestion_demo.py`** — component `ingestion`, portal domain in scope.
  - `import logging` → `from jobfitengine_shared.logging import configure, get_logger`
  - Replace the `basicConfig(...)` block (lines 80-83) + `log = logging.getLogger("ingestion-demo")` (line 84) with:
    ```python
    configure(level=args.log_level)
    log = get_logger("ingestion", "general")
    ```
  - Per-portal lines (106, 109, 118, 120) use `get_logger("ingestion", portal.id)`; convert `%s` to kwargs. Cross-portal (93, 97) stay on `log`.

- [ ] **Step 6: `scripts/run_normalization_demo.py`** — component `normalization`, domain `general` (portal as context).
  - `import logging` → `from jobfitengine_shared.logging import configure, get_logger`
  - Replace `basicConfig(...)` (lines 64-67) + `log = logging.getLogger("normalization-demo")` (line 68) with:
    ```python
    configure(level=args.log_level)
    log = get_logger("normalization", "general")
    ```
  - Convert calls (79, 97, 108, 131, 148) to kwargs; include `portal=portal` where in scope (e.g. line 97 → `log.warn("no artifacts found", portal=portal, path=str(in_dir / portal))`).

- [ ] **Step 7: Verify + smoke-run**

Run:
```bash
grep -rnE "import logging|getLogger|basicConfig" scripts apps/api/app/scripts
```
Expected: no matches.

- [ ] **Step 8: Commit**

```bash
git add scripts apps/api/app/scripts
git commit -m "refactor(scripts): migrate demo scripts to shared logging"
```

---

## Task 14: Docker, compose, env, gitkeep

**Files:**
- Modify: `.env-example`
- Modify: `docker-compose.dev.yml`
- Modify: `docker-compose.yml` (comment only)
- Create: `logs/.gitkeep`

- [ ] **Step 1: Add the logging block to `.env-example`**

After the `# Observability` block, add:
```bash
# --- Logging ---
# Global default level: TRACE | DEBUG | INFO | WARN | ERROR | FATAL.
LOG_LEVEL=INFO
# Per-component overrides (fall back to LOG_LEVEL when unset). Components:
#   ingestion, normalization, deduplication, api.
# Stack traces are written only for a component running at TRACE.
LOG_INGESTION_LEVEL=INFO
LOG_NORMALIZATION_LEVEL=INFO
LOG_DEDUPLICATION_LEVEL=INFO
LOG_API_LEVEL=INFO
# Directory the app writes logs to (inside the container).
LOG_DIR=/var/log/jobfitengine
# Host directory bind-mounted onto LOG_DIR by docker-compose.dev.yml (gitignored).
HOST_LOG_DIR=./logs
```

- [ ] **Step 2: Bind-mount logs in `docker-compose.dev.yml`**

Add `- ${HOST_LOG_DIR:-./logs}:/var/log/jobfitengine` to the `volumes:` list of `api`, `worker`, `scraper-worker`, and `scheduler`. Example for `api`:
```yaml
  api:
    build:
      target: development
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
    volumes:
      - ./apps/api:/app
      - ./packages:/packages
      - ./data:/data
      - ./config:/app/config
      - ./config:/config
      - ./scripts:/scripts
      - ${HOST_LOG_DIR:-./logs}:/var/log/jobfitengine
    ports:
      - "8000:8000"
```

- [ ] **Step 3: Document prod logging mount in `docker-compose.yml`**

Add a comment above the `api` service:
```yaml
  # App services write structured logs to LOG_DIR (default /var/log/jobfitengine).
  # Mount a host path or named volume there in production to persist them.
  api:
```

- [ ] **Step 4: Keep the logs dir in git**

```bash
mkdir -p logs && touch logs/.gitkeep
```
(`.gitignore` already ignores `*.log`, so only `.gitkeep` is tracked.)

- [ ] **Step 5: Commit**

```bash
git add .env-example docker-compose.dev.yml docker-compose.yml logs/.gitkeep
git commit -m "chore(logging): env vars, dev log bind-mount, logs/.gitkeep"
```

---

## Task 15: Observability doc + ADR

**Files:**
- Modify: `docs/components/observability/README.md`
- Create: `docs/decisions/0002-structured-plain-text-logging.md`

- [ ] **Step 1: Update the observability doc**

Change the status line and add an "Implemented" note:
```markdown
Status: Logging implemented (file logs); metrics/traces/dashboards planned.

## Structured logging (implemented)

Plain-text file logging lives in `jobfitengine_shared.logging`
(loguru-backed). Logs land at `<LOG_DIR>/<component>/<domain>/<date>.log`.
Levels are env-configured (`LOG_LEVEL`, `LOG_<COMPONENT>_LEVEL`). The
`LogSink` interface leaves room for JSON / OpenTelemetry / bucket targets
later without touching call sites. See ADR 0002.
```

- [ ] **Step 2: Write ADR 0002**

Create `docs/decisions/0002-structured-plain-text-logging.md`:
```markdown
# ADR 0002: structured plain-text file logging

**Status:** Accepted (2026-05-31)

## Context

The backend used scattered stdlib `logging.getLogger` with no file output,
format, correlation ids, or per-component levels. We needed one structured
logging system writing plain-text `.log` files under
`<component>/<domain>/<date>`.

## Decision

- Use `loguru` (in `packages/shared`) as the engine, wrapped behind a small
  facade (`get_logger`). Rejected: hand-rolling on stdlib `logging`
  (more code for custom levels/format/routing); structlog (heavier to route
  to dynamic per-record file paths).
- Define an in-repo `LogSink` target interface; implement only `FileLogSink`
  now. Future terminal/remote/bucket targets implement the same interface.
- Plain text, one line per event; multi-line only for stack traces. Not JSON.
- Levels via env: `LOG_LEVEL` + `LOG_<COMPONENT>_LEVEL`.
- Stack traces are written only when a component's configured level is TRACE
  (keeps prod ERROR lines one-line; full diagnostics on demand).
- Local wall-clock timestamps (operator readability). This is the one place
  we deviate from the UTC-for-DB convention; DB timestamps stay UTC.

## Consequences

- New repo-wide runtime dependency `loguru` (pure-Python, isolated to the
  logging module).
- Third-party library logs (uvicorn/celery/httpx/playwright) still go to
  stdout/stderr; a stdlib→LogSink bridge is a future option.
- Swapping/adding targets is a new `LogSink`, no call-site churn.
```

- [ ] **Step 3: Commit**

```bash
git add docs/components/observability/README.md docs/decisions/0002-structured-plain-text-logging.md
git commit -m "docs(logging): observability update and ADR 0002"
```

---

## Task 16: Runnable example (2 components × 2 domains)

**Files:**
- Create: `scripts/run_logging_demo.py`

- [ ] **Step 1: Write the demo**

Create `scripts/run_logging_demo.py`:
```python
"""Demonstrate the logging API across components and domains.

Run: python scripts/run_logging_demo.py [--log-dir logs]
Then inspect: logs/ingestion/workew/<date>.log, logs/deduplication/general/<date>.log, ...
"""

from __future__ import annotations

import argparse

from jobfitengine_shared.logging import configure, correlation_context, get_logger


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log-dir", default="logs")
    parser.add_argument("--level", default="INFO")
    args = parser.parse_args()

    # ingestion logs at TRACE so the demo shows a stack trace; everything else at --level.
    configure(level=args.level, component_levels={"ingestion": "TRACE"}, log_dir=args.log_dir)

    with correlation_context() as cid:
        ingest_workew = get_logger("ingestion", "workew")
        ingest_remotive = get_logger("ingestion", "remotive")
        dedup = get_logger("deduplication", "general")
        normalize = get_logger("normalization", "general")

        ingest_workew.info("portal scan started", correlation=cid)
        ingest_workew.debug("fetching listing page", url="https://workew.com/", attempt=1)
        ingest_remotive.info("portal scan complete", jobs=42)
        normalize.info("normalized listing", fields=11)
        dedup.warn("slow cluster merge, retrying", cluster="CL-9", attempt=2)

        try:
            raise TimeoutError("upstream did not respond")
        except TimeoutError as err:
            # ingestion is at TRACE -> this ERROR also writes the stack trace.
            ingest_workew.error("scrape failed", listing="job-123", exc=err)

    print(f"Wrote logs under {args.log_dir}/<component>/<domain>/<date>.log")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run the demo and eyeball output**

Run:
```bash
python scripts/run_logging_demo.py --log-dir /tmp/jfe-logs
cat /tmp/jfe-logs/ingestion/workew/*.log
cat /tmp/jfe-logs/deduplication/general/*.log
```
Expected: lines like `2026-05-31T... INFO     [<cid>] portal scan started [...]`; the ingestion error line is followed by a `Stack trace:` block; dedup file has the WARN line.

- [ ] **Step 3: Commit**

```bash
git add scripts/run_logging_demo.py
git commit -m "docs(logging): runnable demo across components and domains"
```

---

## Task 17: Full verification

- [ ] **Step 1: Rebuild the dev image (loguru into the container)**

Run: `make dev-build`
Expected: build succeeds; `loguru` installed via `pip install -e /packages/shared`.

- [ ] **Step 2: Run the full test suite in Docker**

Run: `make test`
Expected: `test-api`, `test-web`, and `test-packages` (incl. `test-shared`) all PASS.

- [ ] **Step 3: Run all linters**

Run: `make lint`
Expected: ruff + pylint(R) + vulture clean across packages and `/app/app`.

- [ ] **Step 4: Confirm no stdlib logging remains (alembic env excluded)**

Run:
```bash
grep -rnE "import logging|getLogger|basicConfig" packages apps/api/app scripts | grep -v "alembic/env.py"
```
Expected: no matches.

- [ ] **Step 5: End-to-end check in the running stack**

Run:
```bash
make dev-up
# hit the API to generate a correlation id + api logs
curl -s -D - http://localhost:8000/health -o /dev/null | grep -i x-correlation-id
ls -R logs/
```
Expected: an `X-Correlation-ID` response header; `logs/` populated with `<component>/<domain>/<date>.log` files once workers/api emit.

- [ ] **Step 6: Final commit (if any lint fixups)**

```bash
git add -A
git commit -m "chore(logging): lint/test fixups"
```

---

## Self-review notes (addressed in this plan)

- **Spec coverage:** library (Tasks 1-7), env/level config (6, 8, 14), file path + `.log` (5), format incl. correlation bracket + quoting (4), TRACE-verbosity stack traces decision B (4, 6), redaction (3), correlation middleware + Celery (9, 10), full migration of all 18 sites (11-13), Docker/`/var/log/jobfitengine` + host bind (14), README/observability/ADR (7, 15), example ≥2 components × 2 domains (16), all required tests (1-6, 8-10).
- **Type/name consistency:** `get_logger`, `configure`, `configure_from_env`, `component_levels_from_env`, `LoggingConfig.resolve`, `LogSink.emit`, `FileLogSink`, `LineFormatter.format`, `LogRecord` fields, `LogLevel` members are used identically across tasks.
- **Deviation from spec:** `LogLevel.parse` falls back silently (spec mentioned a "one-time warning"); a warning inside the logging layer adds little and is dropped intentionally.
- **Portal-domain follow-ups:** low-level ingestion scrapers/fetchers keep `general` (portal id not threaded there); listed in the spec §9 follow-ups, not forced here.
