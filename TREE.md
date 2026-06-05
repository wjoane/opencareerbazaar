/home/wjoane/Workspace/prototype/jobfitengine
├── AGENTS.md
├── apps
│   ├── api
│   │   ├── alembic
│   │   │   ├── env.py
│   │   │   ├── script.py.mako
│   │   │   └── versions
│   │   │       ├── 0001_ingestion_state.py
│   │   │       ├── 0002_canonical_schema.py
│   │   │       ├── 0003_dedup_schema.py
│   │   │       ├── 0004_add_portal_icon.py
│   │   │       ├── 0005_ingestion_decoupling.py
│   │   │       └── 0006_drop_input_ref_srv_default.py
│   │   ├── alembic.ini
│   │   ├── app
│   │   │   ├── core
│   │   │   │   ├── config.py
│   │   │   │   ├── correlation_middleware.py
│   │   │   │   ├── __init__.py
│   │   │   │   └── logging_setup.py
│   │   │   ├── db
│   │   │   │   ├── base.py
│   │   │   │   ├── __init__.py
│   │   │   │   └── session.py
│   │   │   ├── __init__.py
│   │   │   ├── main.py
│   │   │   ├── models
│   │   │   │   ├── canonical.py
│   │   │   │   ├── cluster.py
│   │   │   │   ├── ingestion.py
│   │   │   │   └── __init__.py
│   │   │   ├── routers
│   │   │   │   ├── clusters.py
│   │   │   │   ├── health.py
│   │   │   │   └── __init__.py
│   │   │   ├── schemas
│   │   │   │   ├── clusters.py
│   │   │   │   └── __init__.py
│   │   │   ├── scripts
│   │   │   │   ├── dedup_demo.py
│   │   │   │   ├── _demo_utils.py
│   │   │   │   ├── ingest_demo.py
│   │   │   │   ├── __init__.py
│   │   │   │   ├── normalize_demo.py
│   │   │   │   └── seed.py
│   │   │   ├── services
│   │   │   │   ├── clusters
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   └── service.py
│   │   │   │   ├── deduplication
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   ├── matchers.py
│   │   │   │   │   └── service.py
│   │   │   │   ├── indexing
│   │   │   │   ├── ingestion
│   │   │   │   │   ├── discovery_run.py
│   │   │   │   │   ├── dispatch.py
│   │   │   │   │   ├── _error_utils.py
│   │   │   │   │   ├── factories.py
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   ├── persistence.py
│   │   │   │   │   ├── scheduler.py
│   │   │   │   │   └── scrape_worker.py
│   │   │   │   ├── __init__.py
│   │   │   │   └── normalization
│   │   │   │       ├── __init__.py
│   │   │   │       └── service.py
│   │   │   └── workers
│   │   │       ├── celery_app.py
│   │   │       ├── dedup_tasks.py
│   │   │       ├── ingestion_tasks.py
│   │   │       ├── __init__.py
│   │   │       └── normalization_tasks.py
│   │   ├── Dockerfile
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   └── tests
│   │       ├── conftest.py
│   │       ├── test_canonical_models.py
│   │       ├── test_celery_logging_signals.py
│   │       ├── test_cluster_api.py
│   │       ├── test_cluster_models.py
│   │       ├── test_company_canonical.py
│   │       ├── test_correlation_middleware.py
│   │       ├── test_dedup_demo_script.py
│   │       ├── test_dedup_engineered_fixtures.py
│   │       ├── test_deduplication_service.py
│   │       ├── test_dedup_matchers.py
│   │       ├── test_dedup_tasks.py
│   │       ├── test_dedup_tiered_matcher.py
│   │       ├── test_discovery_run_service.py
│   │       ├── test_error_utils.py
│   │       ├── test_fuzzy_settings.py
│   │       ├── test_fuzzy_title_tier.py
│   │       ├── test_health.py
│   │       ├── test_ingest_demo_script.py
│   │       ├── test_ingestion_models.py
│   │       ├── test_ingestion_persistence.py
│   │       ├── test_ingestion_tasks.py
│   │       ├── test_logging_setup.py
│   │       ├── test_normalization_service.py
│   │       ├── test_normalization_tasks.py
│   │       ├── test_normalize_demo_script.py
│   │       ├── test_scrape_dispatch_service.py
│   │       ├── test_scrape_parts.py
│   │       ├── test_scrape_worker_service.py
│   │       ├── test_search_frontend_backend.py
│   │       ├── test_settings_llm.py
│   │       ├── test_settings.py
│   │       └── test_spool_store.py
│   └── web
│       ├── Dockerfile
│       ├── package.json
│       ├── README.md
│       ├── public
│       │   └── portal-icons
│       │       ├── actiris-brussels.svg
│       │       ├── ashby.svg
│       │       ├── lever.svg
│       │       ├── realworkfromanywhere.svg
│       │       ├── remotive.svg
│       │       ├── weworkremotely.svg
│       │       └── workew.svg
│       └── src
│           ├── app
│           │   ├── about
│           │   ├── auth
│           │   │   ├── reset-password
│           │   │   ├── sign-in
│           │   │   └── sign-up
│           │   ├── contact
│           │   ├── cookies
│           │   ├── faq
│           │   ├── for-employers
│           │   ├── how-it-works
│           │   ├── jobs
│           │   │   └── [id]
│           │   ├── @modal
│           │   │   └── (.)jobs
│           │   │       └── [id]
│           │   ├── privacy
│           │   └── terms
│           ├── components
│           │   ├── layout
│           │   └── ui
│           ├── features
│           │   ├── applications
│           │   ├── jobs
│           │   │   └── components
│           │   └── profile
│           └── lib
├── CLAUDE.md
├── config
│   ├── portals.example.yml
│   └── portals-yml-reference.md
├── docs
│   ├── class-diagrams.md
│   ├── components
│   │   ├── application-assistant
│   │   │   └── README.md
│   │   ├── auth
│   │   │   └── README.md
│   │   ├── deduplication
│   │   │   └── README.md
│   │   ├── fine-tuning
│   │   │   └── README.md
│   │   ├── ingestion
│   │   │   └── README.md
│   │   ├── job-repository
│   │   │   └── README.md
│   │   ├── llm-gateway
│   │   │   └── README.md
│   │   ├── llm-labeling
│   │   │   └── README.md
│   │   ├── matching
│   │   │   └── README.md
│   │   ├── model-training
│   │   │   └── README.md
│   │   ├── normalization
│   │   │   └── README.md
│   │   ├── observability
│   │   │   └── README.md
│   │   ├── rag
│   │   │   └── README.md
│   │   ├── resume-profile
│   │   │   └── README.md
│   │   ├── shared
│   │   │   └── README.md
│   │   └── web-app
│   │       └── README.md
│   ├── database-schema.md
│   ├── decisions
│   │   ├── 0001-rapidfuzz-in-shared-package.md
│   │   └── 0002-structured-plain-text-logging.md
│   ├── documentation-structure.md
│   ├── future-plans.md
│   ├── implementation-steps.md
│   ├── operations.md
│   ├── project-skeleton.md
│   ├── README.md
│   ├── security-requirements.md
│   ├── sequence-diagrams.md
│   ├── service-apis.md
│   ├── superpowers
│   │   ├── plans
│   │   │   ├── 2026-05-16-extraction-normalization-mvp.md
│   │   │   ├── 2026-05-17-recursive-iterative-extraction.md
│   │   │   ├── 2026-05-18-deduplication-mvp.md
│   │   │   ├── 2026-05-18-fuzzy-enum-matching.md
│   │   │   ├── 2026-05-26-cluster-search-api.md
│   │   │   ├── 2026-05-28-search-frontend-mvp.md
│   │   │   ├── 2026-05-30-ingestion-decoupling.md
│   │   │   ├── 2026-05-31-shared-fuzzy-string-matching.md
│   │   │   ├── 2026-05-31-structured-logging.md
│   │   │   ├── 2026-06-02-logging-coverage.md
│   │   │   ├── 2026-06-04-global-fuzzy-config.md
│   │   │   └── 2026-06-05-llm-extractor.md
│   │   ├── README.md
│   │   └── specs
│   │       ├── 2026-05-16-extraction-normalization-mvp-design.md
│   │       ├── 2026-05-17-recursive-iterative-extraction-design.md
│   │       ├── 2026-05-18-deduplication-mvp-design.md
│   │       ├── 2026-05-18-fuzzy-enum-matching-design.md
│   │       ├── 2026-05-26-cluster-search-api-design.md
│   │       ├── 2026-05-28-search-frontend-mvp-design.md
│   │       ├── 2026-05-30-ingestion-decoupling-design.md
│   │       ├── 2026-05-31-shared-fuzzy-string-matching-design.md
│   │       ├── 2026-05-31-structured-logging-design.md
│   │       ├── 2026-06-02-logging-coverage-design.md
│   │       ├── 2026-06-04-fuzzy-matching-global-config-design.md
│   │       └── 2026-06-05-llm-extractor-design.md
│   ├── system-architecture.md
│   └── ui-ux-guidelines.md
├── infra
│   ├── litellm
│   │   └── config.yaml
│   └── README.md
├── Makefile
├── packages
│   ├── ai
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_ai
│   │   │       ├── __init__.py
│   │   │       └── prompts
│   │   │           ├── __init__.py
│   │   │           ├── library
│   │   │           │   └── normalization
│   │   │           │       └── work_from_anywhere.yaml
│   │   │           ├── model.py
│   │   │           └── registry.py
│   │   └── tests
│   │       ├── __init__.py
│   │       ├── test_prompt_model.py
│   │       ├── test_prompt_registry.py
│   │       └── test_smoke.py
│   ├── deduplication
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_deduplication
│   │   │       ├── contracts.py
│   │   │       ├── enums.py
│   │   │       ├── fuzzy_title.py
│   │   │       ├── __init__.py
│   │   │       └── merge
│   │   │           ├── base.py
│   │   │           ├── __init__.py
│   │   │           └── recency_fill.py
│   │   └── tests
│   │       ├── conftest.py
│   │       ├── __init__.py
│   │       ├── test_contracts.py
│   │       ├── test_enums.py
│   │       ├── test_fuzzy_title.py
│   │       ├── test_merge_recency_fill.py
│   │       └── test_smoke.py
│   ├── documents
│   │   ├── cover_letter_generator
│   │   ├── README.md
│   │   ├── resume_generator
│   │   ├── resume_parser
│   │   └── src
│   ├── ingestion
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_ingestion
│   │   │       ├── config.py
│   │   │       ├── contracts.py
│   │   │       ├── crawler_policy.py
│   │   │       ├── discovery
│   │   │       ├── dom_values.py
│   │   │       ├── hashing.py
│   │   │       ├── http.py
│   │   │       ├── __init__.py
│   │   │       ├── mapping.py
│   │   │       ├── pipeline.py
│   │   │       ├── playwright_runtime.py
│   │   │       ├── request_headers.py
│   │   │       ├── scrapers
│   │   │       ├── storage
│   │   │       └── urls.py
│   │   └── tests
│   ├── llm_gateway
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_llm_gateway
│   │   │       ├── clients
│   │   │       │   ├── base.py
│   │   │       │   ├── fake.py
│   │   │       │   ├── __init__.py
│   │   │       │   └── litellm.py
│   │   │       ├── contracts.py
│   │   │       ├── errors.py
│   │   │       └── __init__.py
│   │   └── tests
│   │       ├── __init__.py
│   │       ├── test_contracts.py
│   │       ├── test_fake_client.py
│   │       ├── test_litellm_client.py
│   │       └── test_smoke.py
│   ├── matching
│   │   ├── features
│   │   ├── inference
│   │   ├── README.md
│   │   ├── src
│   │   └── training
│   ├── normalization
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_normalization
│   │   │       ├── config.py
│   │   │       ├── contracts.py
│   │   │       ├── enums.py
│   │   │       ├── extractors
│   │   │       │   ├── base.py
│   │   │       │   ├── css_selector.py
│   │   │       │   ├── enum_fuzzy.py
│   │   │       │   ├── enum_mapping.py
│   │   │       │   ├── heuristic.py
│   │   │       │   ├── html_to_markdown.py
│   │   │       │   ├── html_to_text.py
│   │   │       │   ├── __init__.py
│   │   │       │   ├── jsonpath.py
│   │   │       │   ├── literal.py
│   │   │       │   ├── llm.py
│   │   │       │   └── regex.py
│   │   │       ├── fingerprint.py
│   │   │       ├── __init__.py
│   │   │       ├── normalizers
│   │   │       │   ├── boolean.py
│   │   │       │   ├── coerce.py
│   │   │       │   ├── date.py
│   │   │       │   ├── __init__.py
│   │   │       │   ├── language.py
│   │   │       │   ├── location.py
│   │   │       │   └── salary.py
│   │   │       ├── pipeline.py
│   │   │       ├── transformers
│   │   │       │   ├── __init__.py
│   │   │       │   ├── string_cleanup.py
│   │   │       │   └── url_normalize.py
│   │   │       └── validators
│   │   │           ├── format_check.py
│   │   │           ├── __init__.py
│   │   │           └── range_check.py
│   │   └── tests
│   └── shared
│       ├── README.md
│       └── src
├── README.md
├── scripts
│   ├── init_local.sh
│   ├── run_dedup_demo.py
│   ├── run_ingestion_demo.py
│   └── run_normalization_demo.py
├── tests
│   ├── integration
│   │   ├── conftest.py
│   │   ├── test_dedup_e2e.py
│   │   ├── test_ingestion_e2e.py
│   │   ├── test_normalization_e2e.py
│   │   └── test_placeholder.py
│   └── README.md
└── TREE.md
