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
