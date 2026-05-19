# Documents package

Status: Planned.

Resume parsing, profile extraction helpers, ATS checks, resume generation, and cover letter generation.

## Design principles

- Keep package code independent from FastAPI route handlers.
- Expose small service interfaces.
- Use Pydantic models for input and output contracts.
- Add unit tests before connecting package code to background workers.
- Do not call external systems directly from deep utility functions. Inject clients instead.

## Suggested internal layout

```text
README.md
src/
  __init__.py
  services/
  schemas/
  clients/
  tests/
```
