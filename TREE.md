/home/wjoane/Workspace/prototype/jobfitengine
├── AGENTS.md
├── apps
│   ├── api
│   │   ├── alembic
│   │   │   ├── env.py
│   │   │   ├── script.py.mako
│   │   │   └── versions
│   │   │       ├── 0001_ingestion_state.py
│   │   │       ├── 0002_canonical_schema.py
│   │   │       └── 0003_dedup_schema.py
│   │   ├── alembic.ini
│   │   ├── app
│   │   │   ├── core
│   │   │   │   ├── config.py
│   │   │   │   └── __init__.py
│   │   │   ├── db
│   │   │   │   ├── base.py
│   │   │   │   ├── __init__.py
│   │   │   │   └── session.py
│   │   │   ├── __init__.py
│   │   │   ├── main.py
│   │   │   ├── models
│   │   │   │   ├── canonical.py
│   │   │   │   ├── cluster.py
│   │   │   │   ├── ingestion.py
│   │   │   │   └── __init__.py
│   │   │   ├── routers
│   │   │   │   ├── health.py
│   │   │   │   └── __init__.py
│   │   │   ├── scripts
│   │   │   │   ├── __init__.py
│   │   │   │   └── seed.py
│   │   │   ├── services
│   │   │   │   ├── deduplication
│   │   │   │   ├── ingestion
│   │   │   │   ├── __init__.py
│   │   │   │   └── normalization
│   │   │   └── workers
│   │   │       ├── celery_app.py
│   │   │       ├── dedup_tasks.py
│   │   │       ├── ingestion_tasks.py
│   │   │       ├── __init__.py
│   │   │       ├── normalization_tasks.py
│   │   │       └── tasks.py
│   │   ├── Dockerfile
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   └── tests
│   │       ├── conftest.py
│   │       ├── test_canonical_models.py
│   │       ├── test_cluster_models.py
│   │       ├── test_dedup_engineered_fixtures.py
│   │       ├── test_deduplication_service.py
│   │       ├── test_dedup_matchers.py
│   │       ├── test_dedup_tasks.py
│   │       ├── test_dedup_tiered_matcher.py
│   │       ├── test_health.py
│   │       ├── test_ingestion_models.py
│   │       ├── test_ingestion_service.py
│   │       ├── test_ingestion_tasks.py
│   │       ├── test_normalization_service.py
│   │       └── test_normalization_tasks.py
│   └── web
│       ├── Dockerfile
│       ├── package.json
│       ├── README.md
│       └── src
│           ├── app
│           │   ├── layout.tsx
│           │   └── page.tsx
│           ├── components
│           └── features
│               ├── applications
│               ├── jobs
│               └── profile
├── CLAUDE.md
├── config
│   ├── portals.example.yml
│   └── portals-yml-reference.md
├── data
│   ├── features
│   ├── labels
│   ├── processed
│   │   └── normalization
│   │       ├── actiris-brussels
│   │       │   └── 2026
│   │       ├── ashby-demo
│   │       │   └── 2026
│   │       ├── lever-palantir
│   │       │   └── 2026
│   │       ├── realworkfromanywhere
│   │       │   └── 2026
│   │       ├── remotive
│   │       │   └── 2026
│   │       ├── _summary.json
│   │       ├── weworkremotely
│   │       │   └── 2026
│   │       └── workew
│   │           └── 2026
│   └── raw
│       └── ingestion
│           ├── actiris-brussels
│           │   └── 2026
│           ├── ashby-demo
│           │   └── 2026
│           ├── lever-palantir
│           │   └── 2026
│           ├── realworkfromanywhere
│           │   └── 2026
│           ├── remotive
│           │   └── 2026
│           ├── weworkremotely
│           │   └── 2026
│           └── workew
│               └── 2026
├── docker-compose.dev.yml
├── docker-compose.prod.yml
├── docker-compose.yml
├── docs
│   ├── class-diagram.mmd
│   ├── class-diagrams.md
│   ├── components
│   │   ├── application-assistant
│   │   │   └── README.md
│   │   ├── auth
│   │   │   └── README.md
│   │   ├── deduplication
│   │   │   └── README.md
│   │   ├── fine-tuning
│   │   │   └── README.md
│   │   ├── ingestion
│   │   │   └── README.md
│   │   ├── job-repository
│   │   │   └── README.md
│   │   ├── llm-gateway
│   │   │   └── README.md
│   │   ├── llm-labeling
│   │   │   └── README.md
│   │   ├── matching
│   │   │   └── README.md
│   │   ├── model-training
│   │   │   └── README.md
│   │   ├── normalization
│   │   │   └── README.md
│   │   ├── observability
│   │   │   └── README.md
│   │   ├── rag
│   │   │   └── README.md
│   │   ├── resume-profile
│   │   │   └── README.md
│   │   └── web-app
│   │       └── README.md
│   ├── database-schema.md
│   ├── database-schema.mmd
│   ├── documentation-structure.md
│   ├── future-plans.md
│   ├── implementation-steps.md
│   ├── operations.md
│   ├── project-skeleton.md
│   ├── README.md
│   ├── security-requirements.md
│   ├── sequence-application-assistant.mmd
│   ├── sequence-diagrams.md
│   ├── sequence-labeling.mmd
│   ├── service-apis.md
│   ├── superpowers
│   │   ├── plans
│   │   │   ├── 2026-05-16-extraction-normalization-mvp.md
│   │   │   ├── 2026-05-17-recursive-iterative-extraction.md
│   │   │   ├── 2026-05-18-deduplication-mvp.md
│   │   │   └── 2026-05-18-fuzzy-enum-matching.md
│   │   ├── README.md
│   │   └── specs
│   │       ├── 2026-05-16-extraction-normalization-mvp-design.md
│   │       ├── 2026-05-17-recursive-iterative-extraction-design.md
│   │       ├── 2026-05-18-deduplication-mvp-design.md
│   │       └── 2026-05-18-fuzzy-enum-matching-design.md
│   ├── system-architecture.md
│   ├── system-architecture.mmd
│   └── ui-ux-guidelines.md
├── infra
│   ├── litellm
│   │   └── config.yaml
│   └── README.md
├── Makefile
├── models
├── packages
│   ├── ai
│   │   ├── agents
│   │   ├── evaluators
│   │   ├── llm_gateway
│   │   ├── prompts
│   │   ├── rag
│   │   ├── README.md
│   │   └── src
│   │       ├── clients
│   │       ├── schemas
│   │       ├── services
│   │       └── tests
│   ├── deduplication
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_deduplication
│   │   │       ├── contracts.py
│   │   │       ├── enums.py
│   │   │       ├── fuzzy_title.py
│   │   │       ├── __init__.py
│   │   │       └── merge
│   │   └── tests
│   │       ├── conftest.py
│   │       ├── __init__.py
│   │       ├── test_contracts.py
│   │       ├── test_enums.py
│   │       ├── test_fuzzy_title.py
│   │       ├── test_merge_recency_fill.py
│   │       └── test_smoke.py
│   ├── documents
│   │   ├── cover_letter_generator
│   │   ├── README.md
│   │   ├── resume_generator
│   │   ├── resume_parser
│   │   └── src
│   ├── ingestion
│   │   ├── connectors
│   │   ├── dedup
│   │   ├── normalizers
│   │   ├── parsers
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_ingestion
│   │   │       ├── config.py
│   │   │       ├── contracts.py
│   │   │       ├── crawler_policy.py
│   │   │       ├── discovery
│   │   │       ├── dom_values.py
│   │   │       ├── hashing.py
│   │   │       ├── http.py
│   │   │       ├── __init__.py
│   │   │       ├── mapping.py
│   │   │       ├── pipeline.py
│   │   │       ├── playwright_runtime.py
│   │   │       ├── request_headers.py
│   │   │       ├── scrapers
│   │   │       ├── storage
│   │   │       └── urls.py
│   │   └── tests
│   │       ├── conftest.py
│   │       ├── fixtures
│   │       │   ├── ashby_board.json
│   │       │   └── lever_board.json
│   │       ├── test_browser_auth.py
│   │       ├── test_click_button_discovery.py
│   │       ├── test_content_hashing.py
│   │       ├── test_contracts.py
│   │       ├── test_crawler_policy.py
│   │       ├── test_filesystem_store.py
│   │       ├── test_html_discovery.py
│   │       ├── test_html_scraper.py
│   │       ├── test_json_discovery.py
│   │       ├── test_json_scraper.py
│   │       ├── test_mapping.py
│   │       ├── test_pagination.py
│   │       ├── test_pipeline_ashby_fixture.py
│   │       ├── test_pipeline_lever_fixture.py
│   │       ├── test_pipeline_policy.py
│   │       ├── test_playwright_driver.py
│   │       ├── test_portal_config.py
│   │       ├── test_rss_feed.py
│   │       ├── test_s3_store.py
│   │       ├── test_sitemap_discovery.py
│   │       └── test_url_canonicalization.py
│   ├── matching
│   │   ├── features
│   │   ├── inference
│   │   ├── README.md
│   │   ├── src
│   │   └── training
│   ├── normalization
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── src
│   │   │   └── jobfitengine_normalization
│   │   │       ├── config.py
│   │   │       ├── contracts.py
│   │   │       ├── enums.py
│   │   │       ├── extractors
│   │   │       ├── fingerprint.py
│   │   │       ├── __init__.py
│   │   │       ├── normalizers
│   │   │       ├── pipeline.py
│   │   │       ├── transformers
│   │   │       └── validators
│   │   └── tests
│   │       ├── conftest.py
│   │       ├── fixtures
│   │       │   ├── golden
│   │       │   ├── __init__.py
│   │       │   ├── raw_actiris.json
│   │       │   ├── raw_ashby.json
│   │       │   ├── raw_lever.json
│   │       │   ├── raw_realworkfromanywhere.json
│   │       │   ├── raw_remotive.json
│   │       │   ├── raw_weworkremotely.json
│   │       │   └── raw_workew.json
│   │       ├── __init__.py
│   │       ├── test_config.py
│   │       ├── test_contracts.py
│   │       ├── test_enum_fuzzy_matcher.py
│   │       ├── test_enums.py
│   │       ├── test_extractor_base.py
│   │       ├── test_extractor_css_selector.py
│   │       ├── test_extractor_enum_mapping.py
│   │       ├── test_extractor_heuristic.py
│   │       ├── test_extractor_html_to_markdown.py
│   │       ├── test_extractor_html_to_text.py
│   │       ├── test_extractor_jsonpath.py
│   │       ├── test_extractor_literal.py
│   │       ├── test_extractor_llm_stub.py
│   │       ├── test_extractor_regex.py
│   │       ├── test_fingerprint.py
│   │       ├── test_normalizer_boolean.py
│   │       ├── test_normalizer_date.py
│   │       ├── test_normalizer_language.py
│   │       ├── test_normalizer_location.py
│   │       ├── test_normalizer_salary.py
│   │       ├── test_pipeline_forward_reference.py
│   │       ├── test_pipeline_iterative_fallback.py
│   │       ├── test_pipeline_per_portal_golden.py
│   │       ├── test_pipeline_per_portal.py
│   │       ├── test_pipeline_post_extraction_canonicalization.py
│   │       ├── test_pipeline_recursive_extraction.py
│   │       ├── test_pipeline_smoke.py
│   │       ├── test_smoke.py
│   │       ├── test_transformer_string_cleanup.py
│   │       ├── test_transformer_url_normalize.py
│   │       └── test_validators.py
│   └── shared
│       ├── README.md
│       └── src
├── README.md
├── scripts
│   ├── init_local.sh
│   ├── run_dedup_demo.py
│   ├── run_ingestion_demo.py
│   └── run_normalization_demo.py
├── tests
│   ├── integration
│   │   ├── conftest.py
│   │   ├── test_dedup_e2e.py
│   │   ├── test_ingestion_e2e.py
│   │   ├── test_normalization_e2e.py
│   │   └── test_placeholder.py
│   └── README.md
└── TREE.md
