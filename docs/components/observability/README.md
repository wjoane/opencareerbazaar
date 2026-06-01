# Observability

Status: Logging implemented (file logs); metrics/traces/dashboards planned.

## Structured logging (implemented)

Plain-text file logging lives in `jobfitengine_shared.logging`
(loguru-backed). Logs land at `<LOG_DIR>/<component>/<domain>/<date>.log`.
Levels are env-configured (`LOG_LEVEL`, `LOG_<COMPONENT>_LEVEL`). The
`LogSink` interface leaves room for JSON / OpenTelemetry / bucket targets
later without touching call sites. See ADR 0002.

## Role

Track service health, workflow reliability, model calls, and ranking quality.

## Architecture

```text
Input boundary
  -> validation
  -> domain service
  -> repository or external client
  -> result contract
  -> observability event
```

## How it works

Emit structured logs, metrics, traces, and eval outputs -> visualize and alert.

## Recommended tech stack

OpenTelemetry, Prometheus, Grafana, structured plain-text file logs (ADR 0002), MLflow, Evidently.

## Implementation guidance

- Define clear Pydantic input and output schemas.
- Keep side effects behind injected clients or repositories.
- Add unit tests before connecting to workers or routes.
- Add integration tests for database, queue, vector DB, or object storage behavior when relevant.
- Log correlation IDs and workflow IDs.
- Update `.env-example` when new configuration is needed.

## First implementation tasks

1. Define domain schemas.
2. Implement one happy-path service method.
3. Add fake clients for tests.
4. Add repository methods or API client methods.
5. Wire the service into a route or worker task.
6. Document expected failure modes.

## Failure modes to handle

- Invalid input.
- External service timeout.
- Duplicate request.
- Partial workflow completion.
- Retry limit exceeded.
- Missing or stale data.

## Definition of done

- Unit tests cover the main behavior.
- Integration test exists if external storage is used.
- Public contracts are documented.
- Logs do not expose secrets or private resume content.
- Any AI output is validated before persistence.
