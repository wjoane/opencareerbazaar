# Structured File Logging — Design

Status: Draft (2026-05-31) — pending maintainer review.

**Date:** 2026-05-31

**Components:** `packages/shared` (new `logging` module), `apps/api`
(`main.py`, `workers/*`, `services/ingestion/*`, `scripts/*`),
`packages/ingestion` (call-site migration), `scripts/*`,
`docker-compose*.yml`, `.env-example`, `docs/`.

Introduces one structured, plain-text file-logging system for the
Python backend, backed by `loguru` and fronted by an in-repo target
interface (`LogSink`). Replaces the scattered stdlib `logging.getLogger`
usage. The Next.js web app is out of scope (browser/console logging does
not fit a server-side `component/domain/date` file tree).

## 1. Context

### 1.1 Current logging (stdlib, scattered, no structure)

~18 modules call `logging.getLogger(__name__)` and emit `%s`-style
records. There is no central configuration (only `logging.basicConfig`
in three demo entry points), no file output, no consistent format, and
**no correlation-ID plumbing** (a repo-wide grep for
correlation/trace/request id finds nothing). Records currently go to
stderr via uvicorn/celery defaults.

| # | Site | Calls |
|---|------|-------|
| 1 | `packages/ingestion/.../playwright_runtime.py` | `warning` |
| 2 | `packages/ingestion/.../pipeline.py` | `warning` |
| 3 | `packages/ingestion/.../crawler_policy.py` | `warning` ×2 (robots) |
| 4 | `packages/ingestion/.../scrapers/html.py` | `debug` |
| 5 | `packages/ingestion/.../discovery/listing_browser.py` | logger |
| 6 | `packages/ingestion/.../scrapers/page_fetcher.py` | logger |
| 7 | `packages/ingestion/.../scrapers/playwright_driver.py` | logger |
| 8 | `scripts/run_normalization_demo.py` | `basicConfig` + logger |
| 9 | `scripts/run_ingestion_demo.py` | `basicConfig` + logger |
| 10 | `apps/api/.../services/ingestion/scrape_worker.py` | logger |
| 11 | `apps/api/.../services/ingestion/discovery_run.py` | logger |
| 12 | `apps/api/.../workers/dedup_tasks.py` | logger |
| 13 | `apps/api/.../workers/ingestion_tasks.py` | `warning`, `info` |
| 14 | `apps/api/.../workers/normalization_tasks.py` | logger |
| 15 | `apps/api/.../scripts/_demo_utils.py` | `basicConfig` |
| 16 | `apps/api/.../scripts/dedup_demo.py` | logger |
| 17 | `apps/api/.../scripts/normalize_demo.py` | logger |
| 18 | `apps/api/.../scripts/ingest_demo.py` | logger |

### 1.2 Config conventions

Configuration is `pydantic-settings` `BaseSettings` reading `.env`
(`apps/api/app/core/config.py`), with comma-string parsing for list
values (CORS). Portals use YAML (`config/portals.yml`). **No JSON config
files exist anywhere.** Maintainer decision (this task): logging levels
are env-driven, not a JSON file.

### 1.3 Components and portals (the path taxonomy)

- **component** = functional area: `ingestion`, `normalization`,
  `deduplication`, `api`.
- **domain** = portal `id` for portal-scoped work, else `general`.
  Portal ids come from `config/portals.yml` and are slugs suitable as
  directory names: `lever-palantir`, `ashby-demo`,
  `realworkfromanywhere`, `workew`, `actiris-brussels`,
  `weworkremotely`, `remotive`. Non-portal work (normalization,
  deduplication, api lifecycle, cross-portal dispatch) → `general`.

### 1.4 Packaging and dependency position

`packages/shared` is the base of the chain
(`shared → ingestion → normalization → deduplication`, and `apps/api`
depends transitively). It already carries one runtime dep (`rapidfuzz`,
isolated to `fuzzy.py`) and keeps `text.py` stdlib-only. The logger
lives here so every component and the API can import it. Packages are
editable-installed into one venv via `pip install -e` (setuptools,
`src/` layout); the authoritative install order is in
`apps/api/Dockerfile`. The container runs as **root**, so
`/var/log/jobfitengine` is writable without a `chown` step.

### 1.5 Runtime surfaces

FastAPI app `app.main:app`; Celery app `app.workers.celery_app` (worker,
scraper-worker, scheduler/beat). Compose services that run Python:
`api`, `worker`, `scraper-worker`, `scheduler`. Standalone demo scripts
under `scripts/` and `apps/api/app/scripts/`.

## 2. Goals

- One plain-text, single-line-per-record logging system for the Python
  backend, writing to `<LOG_DIR>/<component>/<domain>/<YYYY-MM-DD>.log`.
- Built on an existing library (`loguru`) with a thin wrapper; no
  hand-rolled logging core.
- A **target interface** (`LogSink`) so the destination is swappable
  (filesystem / terminal / remote API / bucket); only `FileLogSink`
  implemented now.
- Levels `TRACE DEBUG INFO WARN ERROR FATAL`, configured by a global
  `LOG_LEVEL` with per-component `LOG_<COMPONENT>_LEVEL` overrides.
- An easy API usable from any component: `get_logger(component, domain)`.
- Correlation IDs threaded via `contextvars` (HTTP middleware + per
  Celery task) and rendered when present.
- Secrets never written (key-based redaction safeguard).
- Sensible zero-config defaults; full migration of the §1.1 sites.

## 3. Non-goals / out of scope

- **Web app (`apps/web`)** — browser logging, not a server file tree.
- **Log rotation/retention/shipping, JSON output, OpenTelemetry,
  metrics, tracing** — future `LogSink` implementations or ops concerns;
  the interface leaves room (`docs/components/observability`).
- **Capturing third-party stdlib logs** (uvicorn/celery/httpx/playwright)
  into the file tree — they continue to stderr/stdout (captured by the
  container runtime). A future stdlib→`LogSink` bridge can unify them;
  deliberately excluded here to keep scope tight and avoid conflicting
  with the TRACE-only-stack-trace rule (§5.5).
- **Repointing the legacy unused `API_LOG_LEVEL`** env var (§6).

## 4. Decisions (chosen with the maintainer)

1. **Library + wrapper.** Use `loguru` as the engine (call API, native
   `TRACE`, `bind`, exception capture, thread safety, time source). Add
   it as a `packages/shared` runtime dependency. `structlog` was
   considered and rejected: routing its output to dynamic per-record
   file paths needs more plumbing than loguru's single sink callable.
2. **Own target interface.** Define `LogSink` (`emit(LogRecord)`); a
   single loguru sink converts each loguru record into our `LogRecord`
   and dispatches to the configured `LogSink`. Only `FileLogSink` is
   built. Rationale: loguru's own file sinks take a fixed path at
   registration (only `{time}` tokens) — they cannot route per-record by
   component/portal, and expose no clean remote/bucket abstraction.
3. **Env-driven config.** `LOG_LEVEL` (global, default `INFO`) +
   `LOG_<COMPONENT>_LEVEL` overrides; `LOG_DIR` for the root. `shared`
   reads `os.environ` directly (no pydantic in shared); `apps/api`
   mirrors them onto `Settings` and calls `configure(...)` at startup.
4. **Full migration.** All §1.1 sites move to `get_logger(...)`.
5. **Format.** `2026-05-30T14:25:43.083 INFO     message [k=v, k=v]`
   (§5.5). No component/domain in the line (they are the path); they
   stay in the API. Local (host = container) time, no offset — the
   deliberate exception to AGENTS.md's UTC-for-DB rule (DB timestamps
   stay UTC; logs use wall-clock for operator readability).
6. **Stack traces only at TRACE verbosity.** A supplied exception always
   renders the one-line `error="<Type>: <msg>"`; the multiline traceback
   is written only when the component's *configured* level is `TRACE`
   (`LOG_<COMPONENT>_LEVEL=TRACE`). The same `error`/`fatal` call shows
   just the headline at `INFO` and the full traceback once that component
   is flipped to `TRACE` — preserving today's exception diagnosability,
   gated behind TRACE verbosity.
7. **Correlation id** renders in its own bracket between the level and
   the message (`… INFO     [1e6b78ee] message …`), and is omitted
   entirely when unset. Only optional context stays in the trailing
   `[k=v]` bracket.
8. **Docker.** Container default `LOG_DIR=/var/log/jobfitengine`; dev
   compose bind-mounts `${HOST_LOG_DIR:-./logs}` (gitignored) onto it
   for `api`/`worker`/`scraper-worker`/`scheduler`. Prod mounts a
   host/volume path, documented. Code default `LOG_DIR=logs` (relative)
   so host scripts/tests work with zero config.

## 5. Design

### 5.1 Package layout

```
packages/shared/src/jobfitengine_shared/logging/
  __init__.py        # public API re-exports
  levels.py          # LogLevel enum (+ severity, parse)
  record.py          # LogRecord dataclass
  correlation.py     # ContextVar + set/get/clear + correlation_context()
  redaction.py       # redact(context) -> context
  formatter.py       # LineFormatter: LogRecord -> str (+ stack-trace block)
  sink.py            # LogSink ABC (emit, close)
  file_sink.py       # FileLogSink (path routing, mkdir-p, append, lock)
  engine.py          # configure(), configure_from_env(), loguru bridge + filter, global state
  logger.py          # Logger facade + get_logger()
tests/
  test_log_levels.py
  test_log_formatter.py
  test_log_file_sink.py
  test_logger.py
  test_log_config_env.py
```

`pyproject.toml` gains `loguru>=0.7.0` (runtime). Module name is
`jobfitengine_shared.logging`; internal modules use absolute imports, so
`import loguru` / `import traceback` resolve to the stdlib/site packages,
not the sibling package.

### 5.2 `levels.py`

```python
class LogLevel(IntEnum):
    TRACE = 5
    DEBUG = 10
    INFO = 20
    WARN = 30
    ERROR = 40
    FATAL = 50

    @classmethod
    def parse(cls, value: str | LogLevel, default: "LogLevel") -> "LogLevel": ...
```

Severity values match loguru's numeric scale, so the component filter
can compare `loguru_record["level"].no` directly. `parse` is
case-insensitive and tolerant of unknown strings (→ `default`, with a
one-time warning) so a typo in `.env` never crashes startup.

### 5.3 `record.py`

```python
@dataclass(frozen=True, slots=True)
class LogRecord:
    timestamp: datetime          # tz-aware, local
    level: LogLevel
    component: str
    domain: str
    message: str
    context: Mapping[str, object]    # ordered; already redacted
    correlation_id: str | None
    exc: BaseException | None        # set by the bridge only at TRACE verbosity
```

`LogRecord` is the contract every `LogSink` consumes — the seam that
makes targets swappable without touching call sites or the formatter.

### 5.4 `sink.py` + `file_sink.py`

```python
class LogSink(ABC):
    @abstractmethod
    def emit(self, record: LogRecord) -> None: ...
    def close(self) -> None: ...        # default no-op
```

`FileLogSink(root: Path, formatter: LineFormatter)`:

- `path = root / record.component / record.domain / f"{record.timestamp:%Y-%m-%d}.log"`.
- `path.parent.mkdir(parents=True, exist_ok=True)`; open `"a"`,
  `encoding="utf-8"`; write `formatter.format(record) + "\n"` in one
  `write()` under a `threading.Lock`. Open-append-close per record
  (volumes here are low; handle-caching is a future optimization behind
  the same interface).
- Component/domain are sanitized to a safe path segment (lowercased,
  `[^a-z0-9._-] → -`, non-empty → falls back to `general`) so a stray
  value can never escape `root` or create odd directories.

Future `TerminalLogSink` / `RemoteApiLogSink` / `BucketLogSink` are
documented as not-yet-implemented `LogSink` subclasses.

### 5.5 `formatter.py` — exact line format

Grammar (one physical line per record unless a TRACE stack trace):

```
line        := timestamp " " level8 " " corr message context?
timestamp   := %Y-%m-%dT%H:%M:%S "." SSS        ; local, milliseconds, no offset
level8      := level name left-justified to width 8
corr        := "[" correlation_id "] "           ; whole token omitted when unset
context     := " [" pair ("," " " pair)* "]"     ; omitted when empty
pair        := key "=" value
value       := bare | quoted
bare        := no space, "," "]" "=" '"' or newline
quoted      := '"' (inner '"' -> \" ; newline -> \n) '"'
```

Examples:

```
2026-05-30T14:25:43.083 INFO     [1e6b78ee] User login succeeded
2026-05-30T14:25:43.120 DEBUG    [1e6b78ee] Validating login request [username=jdoe, method=password]
2026-05-30T14:25:43.140 ERROR    [1e6b78ee] scrape failed [portal=workew, error="HTTPError: 503"]
2026-05-31T08:00:00.000 INFO     application startup complete
```

The correlation id is **not** a trailing pair — it has the dedicated
bracket between level and message (above) and is omitted when unset.
Trailing `[k=v]` pairs are the `context` items in insertion order, then
`error` (if an exception was supplied) last. Context value rendering:
`str(value)`, quoted only when it contains a space/comma/`]`/`=`/`"`/
newline; newlines escaped to keep the entry on one line.

**Stack traces (TRACE verbosity only).** A supplied exception always
contributes the one-line `error="<Type>: <message>"` pair. The bridge
(§5.8) attaches the exception to the `LogRecord` only when the
component's configured level is `TRACE`; the formatter then appends:

```
Stack trace:
<traceback.format_exception(record.exc) ...>
```

At any other configured level `record.exc` is `None`, so only the
`error=` pair is written — regardless of the log call's own level.

### 5.6 `logger.py` — facade and loguru wiring

```python
class Logger:
    def __init__(self, bound):            # loguru logger bound to component+domain
        self._log = bound
    def trace(self, message, *, exc=None, **context): ...
    def debug(self, message, *, exc=None, **context): ...
    def info(self,  message, *, exc=None, **context): ...
    def warn(self,  message, *, exc=None, **context): ...
    def error(self, message, *, exc=None, **context): ...
    def fatal(self, message, *, exc=None, **context): ...

def get_logger(component: str, domain: str = "general") -> Logger:
    return Logger(loguru.logger.bind(component=component, domain=domain))
```

`_emit(level, message, exc, context)`:

1. `context = redact(context)` (§5.7); if `exc`: append
   `error=f"{type(exc).__name__}: {exc}"`.
2. `cid = get_correlation_id()`.
3. `bound = self._log.bind(correlationId=cid, context=context, exc=exc)`.
4. `bound.log(level.name, message)`.

The exception object rides in `extra["exc"]` for every level; whether it
becomes a traceback is decided in the bridge (§5.8) by the component's
configured level, not here.

A logger is bound to one (component, domain); spanning portals means
calling `get_logger` again (cheap). `WARN` and `FATAL` are registered
as custom loguru levels (no 30 / 50) at `configure()` time so
`{level}`/`.log("WARN", …)` render those exact names; `TRACE/DEBUG/
INFO/ERROR` are loguru natives.

### 5.7 `redaction.py`

`redact(context)` returns a copy with values replaced by `***` when the
**key** (case-insensitive) is in a sensitive set: `password, passwd,
pwd, secret, token, access_token, refresh_token, api_key, apikey,
authorization, auth, credential(s), private_key, cookie, session, ssn`.
Defense-in-depth for the original requirement "never log secrets"; the
convention remains "do not pass resume/PII content as context."

### 5.8 `engine.py` — configuration and level resolution

```python
@dataclass(frozen=True)
class LoggingConfig:
    level: LogLevel = LogLevel.INFO
    component_levels: Mapping[str, LogLevel] = field(default_factory=dict)
    log_dir: Path = Path("logs")
    def resolve(self, component: str) -> LogLevel:
        return self.component_levels.get(component, self.level)

def configure(*, level=..., component_levels=..., log_dir=..., sink=None) -> None
def configure_from_env(env=os.environ) -> None
```

`configure()`:

- registers `WARN`/`FATAL` loguru levels (idempotent);
- `loguru.logger.remove()` (drop the default stderr sink);
- builds the sink (default `FileLogSink(log_dir, LineFormatter())`; a
  caller may inject any `LogSink`);
- `loguru.logger.add(bridge, level="TRACE", format="{message}",
  filter=component_filter, catch=True)` where:
  - `component_filter(rec)` → `rec["level"].no >= config.resolve(rec["extra"]["component"])`
    (`LogLevel` is an `IntEnum`, so it compares directly against loguru's
    numeric `level.no`; sub-threshold records are dropped before the
    sink — never written);
  - `bridge(message)` builds a `LogRecord` from `message.record`
    (time, level, `extra[component|domain|correlationId|context]`). It
    sets `LogRecord.exc = extra["exc"]` **only when**
    `config.resolve(component) is LogLevel.TRACE`, else `None` — the
    single gate for stack-trace output — then calls `sink.emit(record)`.

Process-global single config (mirrors loguru's own global logger).
Re-`configure()` replaces the sink/filter (used by tests).

`configure_from_env(env)` parses, with defaults:

| Env var | Meaning | Default |
|---|---|---|
| `LOG_LEVEL` | global level | `INFO` |
| `LOG_INGESTION_LEVEL` | `ingestion` override | — |
| `LOG_NORMALIZATION_LEVEL` | `normalization` override | — |
| `LOG_DEDUPLICATION_LEVEL` | `deduplication` override | — |
| `LOG_API_LEVEL` | `api` override | — |
| `LOG_DIR` | root dir | `logs` |

Resolution per record: `LOG_<COMPONENT>_LEVEL` → else `LOG_LEVEL` →
else `INFO`. Per-component env lookup is generic
(`LOG_{component.upper()}_LEVEL`), so a new component works without code
changes; the table above is the documented set.

### 5.9 `correlation.py`

```python
_correlation_id: ContextVar[str | None] = ContextVar("jfe_correlation_id", default=None)
def set_correlation_id(value: str | None) -> Token
def get_correlation_id() -> str | None
def clear_correlation_id(token: Token | None = None) -> None

@contextmanager
def correlation_context(value: str | None = None) -> Iterator[str]:
    # uses value, or generates uuid4().hex[:8] if None; resets on exit
```

- **API:** an HTTP middleware in `app/main.py` reads `X-Correlation-ID`
  then `X-Request-ID`, validates the value against `[A-Za-z0-9._-]{1,128}`,
  and either uses it or falls back to a fresh `uuid4().hex[:8]` when the
  value is absent or fails validation. The resolved id is set for the
  request lifetime and echoed back in `X-Correlation-ID`. The header is
  also listed in `Access-Control-Expose-Headers` so browser clients can
  read it.
- **Workers:** a Celery `task_prerun`/`task_postrun` pair sets/clears the
  id per task using `task_id[:8]`, so all logs within a task share an id.

### 5.10 Migration map

Convention: `get_logger(component, domain)`. `%s`-style calls become
`message` + kwargs. Portal-scoped ingestion sites pass the portal `id`
as `domain` **where it is already in scope**; otherwise `general`. The
exact per-site portal availability is confirmed during implementation —
sites where threading a portal id would require new plumbing default to
`general` and are listed as follow-ups rather than forced.

| Site (from §1.1) | component | domain (target) |
|---|---|---|
| 1 playwright_runtime | ingestion | general (cross-portal runtime) |
| 2 pipeline | ingestion | portal if in scope, else general |
| 3 crawler_policy (robots) | ingestion | portal if in scope, else general |
| 4 scrapers/html | ingestion | portal if in scope, else general |
| 5 discovery/listing_browser | ingestion | portal if in scope, else general |
| 6 scrapers/page_fetcher | ingestion | portal if in scope, else general |
| 7 scrapers/playwright_driver | ingestion | portal if in scope, else general |
| 8 run_normalization_demo | normalization | general (+ `configure_from_env`) |
| 9 run_ingestion_demo | ingestion | general (+ `configure_from_env`) |
| 10 services/ingestion/scrape_worker | ingestion | portal (scrape job carries it) |
| 11 services/ingestion/discovery_run | ingestion | portal (run carries it) |
| 12 workers/dedup_tasks | deduplication | general |
| 13 workers/ingestion_tasks | ingestion | portal for per-portal tasks; general for dispatch |
| 14 workers/normalization_tasks | normalization | general |
| 15 scripts/_demo_utils | api | general (replace `basicConfig`) |
| 16 scripts/dedup_demo | deduplication | general |
| 17 scripts/normalize_demo | normalization | general |
| 18 scripts/ingest_demo | ingestion | general |

normalization/deduplication stay `general` (per the maintainer rule
"logs unrelated to portals → general"); portal-scoping those is a noted
follow-up, not part of this change.

### 5.11 Docker / compose / env

- `.env-example`: add a `# Logging` block documenting `LOG_LEVEL`,
  the four `LOG_<COMPONENT>_LEVEL` vars, `LOG_DIR=/var/log/jobfitengine`,
  and `HOST_LOG_DIR=./logs` (compose host bind source).
- `docker-compose.dev.yml`: add
  `- ${HOST_LOG_DIR:-./logs}:/var/log/jobfitengine` to `api`, `worker`,
  `scraper-worker`, `scheduler`.
- `docker-compose.yml` (base/prod): documented to mount a host/volume
  path at `/var/log/jobfitengine`; no bind added by default.
- `apps/api/app/core/config.py`: add `log_level: str = "INFO"`,
  `log_dir: str = "/var/log/jobfitengine"`, and per-component fields
  (or a resolver) feeding `configure(...)` at API and worker startup.
- `.gitignore` already ignores `*.log`; add `logs/.gitkeep` so the
  default host dir exists.

### 5.12 Dependencies & build

- `packages/shared/pyproject.toml`: `dependencies += ["loguru>=0.7.0"]`.
- No Dockerfile install-order change: `pip install -e /packages/shared`
  already runs first and resolves `loguru` from PyPI. Update the shared
  README dependency-position note to mention loguru.
- No new dependency in any other package (they import the shared logger).

## 6. Behavior changes (intentional, documented)

- All backend logs now go to `<LOG_DIR>/<component>/<domain>/<date>.log`
  in the §5.5 format instead of stderr. Third-party library logs
  (uvicorn/celery/httpx/playwright) still go to stderr/stdout.
- Demo scripts call `configure_from_env()` instead of
  `logging.basicConfig`.
- New runtime dependency `loguru` in `packages/shared` (hence repo-wide).
- New env vars (§5.8/§5.11). The pre-existing `API_LOG_LEVEL` in
  `.env-example` is unused today (`Settings` ignores it) and is left
  untouched; the new per-component var for the API is `LOG_API_LEVEL`.
  The near-duplicate is called out here to avoid confusion.
- Logs use local wall-clock time (no offset); DB timestamps remain UTC.

## 7. Acceptance criteria

- `from jobfitengine_shared.logging import get_logger, configure` works
  after `pip install -e packages/shared`.
- `get_logger("ingestion", "workew").info("x", a=1)` writes one line to
  `<LOG_DIR>/ingestion/workew/<today>.log` in the §5.5 format; file
  extension is `.log`.
- Global `LOG_LEVEL` respected; `LOG_<COMPONENT>_LEVEL` overrides it;
  sub-threshold records are not written.
- A supplied exception always adds `error="..."`; the `Stack trace:`
  block appears only when that component's configured level is `TRACE`.
- Correlation id, when set, renders in its own bracket; secrets-keyed context renders
  `***`.
- All §1.1 sites use `get_logger`; no `logging.getLogger`/`basicConfig`
  remains in app/worker/script code (alembic env excluded).
- `make test-shared` and the existing suites pass; lint/format/type pass
  (ruff 100, mypy strict, pylint R).
- Docs updated (§8); ADR `0002` recorded.

## 8. Testing

`packages/shared/tests/`:

- `test_log_levels.py` — `parse` (case, unknown→default), ordering,
  loguru severity alignment.
- `test_log_formatter.py` — exact line for INFO/DEBUG/ERROR; empty vs
  non-empty context; quoting (space/comma/quote/newline); correlationId
  in its own bracket before the message (omitted when unset); `error=`
  from exc; `Stack trace:` block present only at `TRACE` verbosity (for
  any call carrying an exception), absent otherwise. Timestamp asserted by regex
  (`\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}`), other parts exact.
- `test_log_file_sink.py` — path `<root>/<component>/<domain>/<date>.log`
  via `tmp_path`; `.log` extension; dirs created; appends; segment
  sanitization; one physical line for a normal record.
- `test_logger.py` — end-to-end through `configure(sink=...)` /
  `get_logger`: global level respected; component override; sub-threshold
  suppressed; correlation id from `contextvars`; redaction; TRACE
  stack-trace present, ERROR absent.
- `test_log_config_env.py` — `configure_from_env` defaults and
  `LOG_LEVEL` / `LOG_<COMPONENT>_LEVEL` / `LOG_DIR` parsing; unknown
  level string falls back.

Tests reset loguru between cases (remove/re-add sinks) via a fixture.
Determinism: regex for timestamps; today's date computed in-test for the
path; injected in-memory `LogSink` where file I/O is not under test.

Existing package/app suites must stay green after the call-site
migration (assertions on log *content* are not currently relied upon).

## 9. Follow-ups

- Thread portal ids through ingestion sites currently defaulting to
  `general` (2–7, 13-dispatch) once the surrounding code carries the
  portal in scope.
- Optional stdlib→`LogSink` bridge to capture third-party library logs.
- Additional `LogSink`s (terminal for local dev, bucket/remote for prod)
  and handle-caching / `enqueue` for higher volumes.
- Decide whether normalization/deduplication should be portal-scoped
  rather than `general`.
- Reconcile or remove the legacy unused `API_LOG_LEVEL` env var.
