# Documentation structure

This repository separates current behavior from roadmap material. Keep that split explicit so readers know what they can run today.

## Sources of truth

| Content type | Primary location | Notes |
|---|---|---|
| Current project overview | [`../README.md`](../README.md) | Should describe only implemented behavior plus a short roadmap pointer. |
| Documentation map and labels | [`README.md`](README.md) and this file | Keep status labels and ownership rules here. |
| Current architecture | [`system-architecture.md`](system-architecture.md) | Diagrams must label planned services and flows. |
| Current HTTP API | [`service-apis.md`](service-apis.md) | Implemented endpoints first; planned endpoint groups belong in [`future-plans.md`](future-plans.md). |
| Current database schema | [`database-schema.md`](database-schema.md) | Reflect SQLAlchemy models and Alembic migrations. Planned tables must be marked planned. |
| Component behavior | `docs/components/<component>/README.md` | Owns current boundaries, runtime behavior, tests, and deferred work for that component. |
| Package-local usage | `packages/<package>/README.md` | Owns package boundary, install/test commands, and public surface. |
| Application-local usage | `apps/<app>/README.md` | Owns app responsibilities, local commands, and current limitations. |
| Roadmap | [`future-plans.md`](future-plans.md) | Owns deferred product areas, endpoint groups, and data areas. |
| Historical specs/plans | `docs/superpowers/` | Preserve rationale; do not treat as current status unless cross-checked with code. |

## Status labels

Use one of these labels near the top of any component or system doc whose status may be ambiguous:

- `Implemented`: code, tests, and local runtime wiring exist.
- `Partially implemented`: core code exists, but public routes, workers, demos, or UI are incomplete.
- `Planned`: design or roadmap only.
- `Historical design note`: preserved planning context.

Avoid unlabeled roadmap language such as "will", "future", or "planned" in current-behavior sections. Put that material in a `Deferred work` section or in [`future-plans.md`](future-plans.md).

## Update checklist

When behavior changes:

1. Update the component README first.
2. Update package or app README files that expose commands, boundaries, or public contracts.
3. Update [`service-apis.md`](service-apis.md) for public HTTP routes.
4. Update [`database-schema.md`](database-schema.md) and [`database-schema.mmd`](database-schema.mmd) for schema changes.
5. Update [`system-architecture.md`](system-architecture.md) and Mermaid sources when runtime service boundaries change.
6. Update [`future-plans.md`](future-plans.md) when planned work becomes implemented or gets deferred.
7. Leave historical specs intact unless adding a short status note prevents confusion.

## Duplication rules

- Do not duplicate endpoint lists in both current API docs and roadmap docs. Current endpoints live in [`service-apis.md`](service-apis.md); planned endpoint groups live in [`future-plans.md`](future-plans.md).
- Do not duplicate full schema field catalogs across component docs. Component docs may summarize; [`database-schema.md`](database-schema.md) owns the current relational schema.
- Do not document Compose service ports in `.env` unless Compose actually reads them. The current port bindings live in the Compose overlay files.
- Keep component READMEs focused on behavior and boundaries. Keep long design rationale in `docs/superpowers/`.

## Diagram policy

Mermaid diagrams must state whether they show current runtime behavior or target architecture. If a diagram mixes both, use labels such as `planned` on planned nodes/edges.
