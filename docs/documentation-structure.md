# Documentation structure

The documentation map, ownership rules, and status labels — the single
meta-doc for where documentation lives and where changes should land. This
repository separates current behavior from roadmap material; keep that split
explicit so readers know what they can run today.

## Documentation map

| Document | Purpose |
|---|---|
| [`../README.md`](../README.md) | The entry point: system overview, module map, getting started, API surface, configuration, testing, runbook, troubleshooting. |
| [`system-architecture.md`](system-architecture.md) | Current runtime architecture and explicitly marked planned extensions. |
| [`database-schema.md`](database-schema.md) | Current relational schema and separately marked planned data areas. |
| [`operations.md`](operations.md) | Deployment, monitoring, backup, and recovery guidance. |
| [`security-requirements.md`](security-requirements.md) | Security, privacy, and compliance requirements (largely planned; auth is not implemented). |
| [`future-plans.md`](future-plans.md) | The roadmap: planned areas, phased milestones, planned UX, deferred technical options. |
| [`components/{ingestion,normalization,deduplication}/README.md`](components/) | Deep-dives for the shipped pipeline stages. |
| [`decisions/`](decisions/) | ADRs (point-in-time records; link, never merge). |
| [`../config/portals-yml-reference.md`](../config/portals-yml-reference.md) | Canonical portal-config field reference (ingestion + normalization + enhancement blocks). |
| `packages/<package>/README.md`, `apps/<app>/README.md` | Canonical usage docs: boundaries, public surface, local commands. |
| [`superpowers/`](superpowers/) | Historical specs/plans — rationale only, never current status. |

## Sources of truth

| Content type | Primary location | Notes |
|---|---|---|
| Current project overview, HTTP API, repo layout | [`../README.md`](../README.md) | Describes only implemented behavior plus a roadmap pointer. Planned endpoint groups belong in [`future-plans.md`](future-plans.md). |
| Current architecture | [`system-architecture.md`](system-architecture.md) | Diagrams must label planned services and flows. |
| Current database schema | [`database-schema.md`](database-schema.md) | Reflect SQLAlchemy models and Alembic migrations. Planned tables must be marked planned. |
| Pipeline-stage behavior | `docs/components/<component>/README.md` | Owns current boundaries, runtime behavior, tests, and deferred work for ingestion/normalization/deduplication. Enhancement's canonical doc is `packages/enhancement/README.md`. |
| Package-local usage | `packages/<package>/README.md` | Owns package boundary, install/test commands, and public surface. |
| Application-local usage | `apps/<app>/README.md` | Owns app responsibilities, local commands, and current limitations. |
| Roadmap | [`future-plans.md`](future-plans.md) | Owns deferred product areas, endpoint groups, data areas, planned UX, and the milestone history. |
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

1. Update the component deep-dive (or the owning package README) first.
2. Update package or app README files that expose commands, boundaries, or public contracts.
3. Update the root [`README.md`](../README.md) for public HTTP routes, Make targets, or the demo flow.
4. Update [`database-schema.md`](database-schema.md) for schema changes.
5. Update [`system-architecture.md`](system-architecture.md) when runtime service boundaries change.
6. Update [`future-plans.md`](future-plans.md) when planned work becomes implemented or gets deferred.
7. Update `.env-example` when configuration changes (label unwired variables "future work").
8. Leave historical specs intact unless adding a short status note prevents confusion.

## Duplication rules

- Do not duplicate endpoint or task lists across docs. Current surfaces live in the root README (summarized in [`operations.md`](operations.md)'s queue table); planned endpoint groups live in [`future-plans.md`](future-plans.md).
- Do not duplicate full schema field catalogs across component docs. Component docs may summarize; [`database-schema.md`](database-schema.md) owns the current relational schema.
- Do not document Compose service ports in `.env` unless Compose actually reads them. The current port bindings live in the Compose overlay files.
- Keep component deep-dives focused on behavior and boundaries. Keep long design rationale in `docs/superpowers/`.
- Do not hand-maintain generated artifacts (full directory trees, standalone `.mmd` copies of inline diagrams). Generate them on demand or keep the single inline copy — hand-maintained duplicates were removed in M22 after drifting.

## Diagram policy

Mermaid diagrams live inline in the Markdown docs (no standalone `.mmd` copies) and must state whether they show current runtime behavior or target architecture. If a diagram mixes both, use labels such as `planned` on planned nodes/edges.
