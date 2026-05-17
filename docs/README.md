# Documentation index

This folder contains system-level and component-level documentation for `jobfitengine.com`.

## System documentation

| Document | Purpose |
|---|---|
| [`system-architecture.md`](system-architecture.md) | End-to-end architecture and service boundaries. |
| [`database-schema.md`](database-schema.md) | Relational schema, vector collections, and ER diagram. |
| [`project-skeleton.md`](project-skeleton.md) | Repository structure and ownership. |
| [`class-diagrams.md`](class-diagrams.md) | Core domain class diagrams. |
| [`sequence-diagrams.md`](sequence-diagrams.md) | Important runtime flows. |
| [`service-apis.md`](service-apis.md) | API design and endpoint contracts. |
| [`ui-ux-guidelines.md`](ui-ux-guidelines.md) | Product UX principles and screen guidance. |
| [`implementation-steps.md`](implementation-steps.md) | Step-by-step implementation plan. |
| [`operations.md`](operations.md) | Deployment, monitoring, backup, and recovery guidance. |
| [`security-requirements.md`](security-requirements.md) | Security, privacy, and compliance requirements. |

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
