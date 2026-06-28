# Documentation index

This folder contains system-level and component-level documentation for `jobfitengine.com`.

## Status labels

Documentation uses these status labels:

| Label | Meaning |
|---|---|
| Implemented | Code, tests, and local runtime wiring exist. |
| Partially implemented | Core code exists, but public routes, workers, demos, or UI are incomplete. |
| Planned | Roadmap material; do not treat as available behavior. |
| Historical design note | Preserved implementation planning context; component READMEs and current docs are authoritative. |

See [`documentation-structure.md`](documentation-structure.md) for where future documentation changes should land.

## System documentation

| Document | Purpose |
|---|---|
| [`system-architecture.md`](system-architecture.md) | Current runtime architecture and explicitly marked planned extensions. |
| [`database-schema.md`](database-schema.md) | Current relational schema and separately marked planned data areas. |
| [`project-skeleton.md`](project-skeleton.md) | Repository structure and ownership. |
| [`class-diagrams.md`](class-diagrams.md) | Conceptual service responsibility diagrams. |
| [`sequence-diagrams.md`](sequence-diagrams.md) | Current and planned runtime flows, labeled by status. |
| [`service-apis.md`](service-apis.md) | Implemented endpoint list and planned API groups. |
| [`ui-ux-guidelines.md`](ui-ux-guidelines.md) | Product UX principles and screen guidance. |
| [`implementation-steps.md`](implementation-steps.md) | Roadmap sequence, not a live status source. |
| [`demo-flow-remediation.md`](demo-flow-remediation.md) | Implementation notes for the developer demo flow: ingestion, enhancement, normalization, and dedup run end to end against the dev stack via `make ingest-demo`, `make normalize-demo`, `make enhance-demo`, and `make dedup-demo` (the `enhance-demo` stage was inserted in M15). |
| [`operations.md`](operations.md) | Deployment, monitoring, backup, and recovery guidance. |
| [`security-requirements.md`](security-requirements.md) | Security, privacy, and compliance requirements. |
| [`future-plans.md`](future-plans.md) | Deferred product areas, planned APIs, and planned data areas. |
| [`documentation-structure.md`](documentation-structure.md) | Documentation ownership, status labels, and update checklist. |

## Mermaid sources

Standalone Mermaid diagrams are stored beside the Markdown docs:

- [`system-architecture.mmd`](system-architecture.mmd)
- [`database-schema.mmd`](database-schema.mmd)
- [`class-diagram.mmd`](class-diagram.mmd)
- [`sequence-labeling.mmd`](sequence-labeling.mmd)
- [`sequence-application-assistant.mmd`](sequence-application-assistant.mmd)

## Component documentation

Component READMEs live under [`components/`](components/):

- [`components/ingestion/README.md`](components/ingestion/README.md) — see also [`config/portals-yml-reference.md`](../config/portals-yml-reference.md) for the full portal-config field reference (ingestion + normalization)
- [`components/normalization/README.md`](components/normalization/README.md)
- [`components/deduplication/README.md`](components/deduplication/README.md)
- [`components/job-repository/README.md`](components/job-repository/README.md)
- [`components/resume-profile/README.md`](components/resume-profile/README.md)
- [`components/rag/README.md`](components/rag/README.md)
- [`components/llm-gateway/README.md`](components/llm-gateway/README.md)
- [`components/llm-labeling/README.md`](components/llm-labeling/README.md)
- [`components/matching/README.md`](components/matching/README.md)
- [`components/application-assistant/README.md`](components/application-assistant/README.md)
- [`components/web-app/README.md`](components/web-app/README.md)
- [`components/model-training/README.md`](components/model-training/README.md)
- [`components/fine-tuning/README.md`](components/fine-tuning/README.md)
- [`components/observability/README.md`](components/observability/README.md)
- [`components/auth/README.md`](components/auth/README.md)

## Historical design notes

Files under [`superpowers/`](superpowers/) are retained as implementation history. They are useful for rationale, but they are not the source of truth for current behavior once component READMEs and system docs have been updated. See [`superpowers/README.md`](superpowers/README.md) before using those files.
