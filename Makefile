SHELL := /bin/bash

DC := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

COMPOSE_DEV := $(DC) -f docker-compose.yml -f docker-compose.dev.yml
# CI runs the same targets on the images alone, without a terminal:
#   make test COMPOSE_DEV="$(COMPOSE_CI)" EXEC_FLAGS=-T
COMPOSE_CI := $(DC) -f docker-compose.yml -f docker-compose.ci.yml
EXEC_FLAGS ?=
COMPOSE_PROD := $(DC) -f docker-compose.yml -f docker-compose.prod.yml

.PHONY: help env test test-api test-web test-packages test-shared test-llm-gateway test-ai test-ingestion test-normalization test-deduplication test-enhancement test-documents test-matching test-integration lint lint-api lint-web lint-packages lint-shared lint-llm-gateway lint-ai lint-ingestion lint-normalization lint-deduplication lint-enhancement lint-documents lint-matching format format-local ingest-demo ingest-demo-portal full-scan full-scan-portal normalize-demo normalize-demo-portal enhance-demo dedup-demo dedup-demo-portal dedup-demo-reset ingest-files-demo normalize-files-demo normalize-files-demo-portal dev-up dev-build dev-up-core dev-build-core dev-down dev-logs api-shell web-shell db-migrate db-revision user-list user-promote user-demote user-reset-password clean prod-up prod-down


help:
	@echo "OpenCareerBazaar developer commands"
	@echo ""
	@echo "Production:"
	@echo "  make prod-up              Start production-style stack"
	@echo "  make prod-down            Stop production-style stack"
	@echo ""
	@echo "Development:"
	@echo "  make env                  Copy .env-example to .env if missing"
	@echo "  make dev-up               Start full development stack"
	@echo "  make dev-build            Build all development images"
	@echo "  make dev-up-core          Start core services only (postgres minio api web)"
	@echo "  make dev-build-core       Build core service images only"
	@echo "  make dev-down             Stop development stack"
	@echo "  make dev-logs             Tail development logs"
	@echo ""
	@echo "Shells:"
	@echo "  make api-shell            Open shell in API container"
	@echo "  make web-shell            Open shell in web container"
	@echo ""
	@echo "Database:"
	@echo "  make db-migrate           Run Alembic migrations"
	@echo "  make db-revision msg=...  Create Alembic revision"
	@echo ""
	@echo "User management:"
	@echo "  make user-list                              List all users"
	@echo "  make user-promote EMAIL=user@example.com    Promote a user to admin"
	@echo "  make user-demote EMAIL=user@example.com     Demote an admin to user"
	@echo "  make user-reset-password EMAIL=user@example.com  Reset a user's password"
	@echo ""
	@echo "Cleanup:"
	@echo "  make clean                Remove containers, volumes, and local cache"
	@echo ""
	@echo "Test:"
	@echo "  make test                 Run API, web, and package tests"
	@echo "  make test-api             Run API tests"
	@echo "  make test-web             Run web tests"
	@echo "  make test-packages        Run tests for all repo packages"
	@echo "  make test-shared          Run shared package tests"
	@echo "  make test-llm-gateway     Run llm_gateway package tests"
	@echo "  make test-ai              Run ai package tests"
	@echo "  make test-ingestion       Run ingestion package tests"
	@echo "  make test-normalization   Run normalization package tests"
	@echo "  make test-enhancement     Run enhancement package tests"
	@echo "  make test-documents       Run documents package tests"
	@echo "  make test-matching        Run matching package tests"
	@echo "  make test-deduplication   Run deduplication package tests"
	@echo "  make test-integration     Run integration tests"
	@echo ""
	@echo "Lint:"
	@echo "  make lint                 Run linters (API, web, packages)"
	@echo "  make lint-api             Run linters for the API"
	@echo "  make lint-web             Run linters for the web app"
	@echo "  make lint-packages        Run linters for all repo packages"
	@echo "  make lint-shared          Run shared package linters"
	@echo "  make lint-llm-gateway     Run llm_gateway package linters"
	@echo "  make lint-ai              Run ai package linters"
	@echo "  make lint-ingestion       Run ingestion package linters"
	@echo "  make lint-normalization   Run normalization package linters"
	@echo "  make lint-enhancement     Run enhancement package linters"
	@echo "  make lint-documents       Run documents package linters"
	@echo "  make lint-matching        Run matching package linters"
	@echo "  make lint-deduplication   Run deduplication package linters"
	@echo "  make format               Format code"
	@echo "  make format-local         Same, with ruff and prettier installed on this machine"
	@echo ""
	@echo "Demos (dev compose stack, Postgres + MinIO/S3 backed):"
	@echo "  make ingest-demo                           Scrape enabled portals into Postgres + MinIO via the api container"
	@echo "  make ingest-demo-portal portal=<id>        Same, restricted to one portal"
	@echo "  make full-scan                              Force a full (unbounded) discovery scan for enabled portals, sequentially"
	@echo "  make full-scan-portal portal=<id>          Same, restricted to one portal"
	@echo "  make normalize-demo                        Drain queued normalizer_jobs and persist canonical rows + enhancer_jobs"
	@echo "  make normalize-demo-portal portal=<id>     Same, restricted to one portal"
	@echo "  make enhance-demo                          Drain queued cluster enhancer_jobs (LLM gap-fill, terminal stage)"
	@echo "  make dedup-demo                            Drain pending dedup_jobs and assign clusters"
	@echo "  make dedup-demo-portal portal=<id>         Same, restricted to one portal"
	@echo "  make dedup-demo-reset                      Wipe clusters and re-run dedup from scratch"
	@echo ""
	@echo "Package demos (filesystem only, no Postgres):"
	@echo "  make ingest-files-demo                     Scrape enabled portals into data/raw/ingestion"
	@echo "  make normalize-files-demo                  Normalize raw artifacts from data/raw/ingestion into data/processed/normalization"
	@echo "  make normalize-files-demo-portal portal=<id>  Same, restricted to one portal"

env:
	@test -f .env || cp .env-example .env

_dev_env: env

_dev_cmd = $(COMPOSE_DEV)
# Keeps test logs out of the real log folder and test tasks out of the live queue.
_test_exec = $(_dev_cmd) exec $(EXEC_FLAGS) -e LOG_DIR=/tmp/test-logs -e CELERY_BROKER_URL=memory://
_prod_cmd = $(COMPOSE_PROD)

prod-up: _dev_env
	$(_prod_cmd) up -d --build

prod-down:
	$(_prod_cmd) down

dev-up: _dev_env
	$(_dev_cmd) up -d --build

dev-build: _dev_env
	$(_dev_cmd) build

dev-up-core: _dev_env
	$(_dev_cmd) up -d --no-deps postgres minio api web litellm ollama

dev-build-core: _dev_env
	$(_dev_cmd) build postgres minio api web litellm ollama

dev-down:
	$(_dev_cmd) down

dev-logs:
	$(_dev_cmd) logs -f --tail=200

api-shell:
	$(_dev_cmd) exec $(EXEC_FLAGS) api bash

web-shell:
	$(_dev_cmd) exec $(EXEC_FLAGS) web sh

db-migrate:
	$(_dev_cmd) exec $(EXEC_FLAGS) api alembic upgrade head

db-revision:
	@test -n "$(msg)" || (echo "Usage: make db-revision msg='describe change'" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api alembic revision --autogenerate -m "$(msg)"

user-list:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.manage_users list

user-promote:
	@test -n "$(EMAIL)" || (echo "Error: EMAIL required. Usage: make user-promote EMAIL=user@example.com" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.manage_users promote $(EMAIL)

user-demote:
	@test -n "$(EMAIL)" || (echo "Error: EMAIL required. Usage: make user-demote EMAIL=user@example.com" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.manage_users demote $(EMAIL)

user-reset-password:
	@test -n "$(EMAIL)" || (echo "Error: EMAIL required. Usage: make user-reset-password EMAIL=user@example.com" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.manage_users reset-password $(EMAIL)

clean:
	$(_dev_cmd) down -v --remove-orphans
	rm -rf apps/web/.next apps/web/node_modules apps/api/.pytest_cache apps/api/.ruff_cache

test: test-api test-web test-packages

test-api:
	$(_test_exec) api pytest

test-web:
	$(_dev_cmd) exec $(EXEC_FLAGS) web npm test

test-packages: test-shared test-llm-gateway test-ai test-ingestion test-normalization test-deduplication test-enhancement test-documents test-matching

test-shared:
	$(_test_exec) -w /packages/shared api python -m pytest

test-llm-gateway:
	$(_test_exec) -w /packages/llm_gateway api python -m pytest

test-ai:
	$(_test_exec) -w /packages/ai api python -m pytest

test-ingestion:
	$(_test_exec) -w /packages/ingestion api python -m pytest

test-normalization:
	$(_test_exec) -w /packages/normalization api python -m pytest

test-enhancement:
	$(_test_exec) -w /packages/enhancement api python -m pytest

test-documents:
	$(_test_exec) -w /packages/documents api python -m pytest

test-matching:
	$(_test_exec) -w /packages/matching api python -m pytest

test-deduplication:
	$(_test_exec) -w /packages/deduplication api python -m pytest

test-integration:
	$(_test_exec) \
		-e INGESTION_INTEGRATION_TEST=1 \
		-e NORMALIZATION_INTEGRATION_TEST=1 \
		-e DOCUMENTS_INTEGRATION_TEST=1 \
		api pytest /tests/integration

lint: lint-packages lint-api lint-web

lint-api:
	$(_dev_cmd) exec $(EXEC_FLAGS) api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) api mypy app
	$(_dev_cmd) exec $(EXEC_FLAGS) api pylint app tests
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m vulture /app/app --min-confidence 80 --exclude /app/app/services/documents/object_store.py

lint-web:
	$(_dev_cmd) exec $(EXEC_FLAGS) web npm run lint
	$(_dev_cmd) exec $(EXEC_FLAGS) web npm run knip

lint-packages: lint-shared lint-llm-gateway lint-ai lint-ingestion lint-normalization lint-deduplication lint-enhancement lint-documents lint-matching

lint-shared:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/shared api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/shared api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/shared api python -m pylint src/opencareerbazaar_shared tests
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m vulture /packages/shared/src /packages/ingestion/src /packages/normalization/src /packages/deduplication/src /app/app --min-confidence 80 --exclude "/packages/ingestion/src/opencareerbazaar_ingestion/storage/s3.py,/app/app/services/documents/object_store.py"

lint-llm-gateway:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/llm_gateway api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/llm_gateway api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/llm_gateway api python -m pylint src/opencareerbazaar_llm_gateway tests
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m vulture /packages/llm_gateway/src /packages/normalization/src /app/app --min-confidence 80 --exclude /app/app/services/documents/object_store.py

lint-ai:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/ai api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/ai api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/ai api python -m pylint src/opencareerbazaar_ai tests
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m vulture /packages/ai/src /packages/normalization/src /app/app --min-confidence 80 --exclude /app/app/services/documents/object_store.py

lint-ingestion:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/ingestion api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/ingestion api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/ingestion api python -m pylint src/opencareerbazaar_ingestion tests
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m vulture /packages/ingestion/src /packages/normalization/src /app/app --min-confidence 80 --exclude "/packages/ingestion/src/opencareerbazaar_ingestion/storage/s3.py,/app/app/services/documents/object_store.py"

lint-normalization:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/normalization api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/normalization api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/normalization api python -m pylint src/opencareerbazaar_normalization tests

lint-enhancement:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/enhancement api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/enhancement api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/enhancement api python -m pylint src/opencareerbazaar_enhancement tests
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m vulture /packages/normalization/src /packages/deduplication/src /app/app --min-confidence 80 --exclude /app/app/services/documents/object_store.py

lint-documents:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/documents api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/documents api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/documents api python -m pylint src/opencareerbazaar_documents tests

lint-matching:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/matching api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/matching api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/matching api python -m pylint src/opencareerbazaar_matching tests

lint-deduplication:
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/deduplication api ruff check .
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/deduplication api mypy src
	$(_dev_cmd) exec $(EXEC_FLAGS) -w /packages/deduplication api python -m pylint src/opencareerbazaar_deduplication tests
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m vulture /packages/deduplication/src /app/app --min-confidence 80 --exclude /app/app/services/documents/object_store.py

format:
	$(_dev_cmd) exec $(EXEC_FLAGS) api ruff format . /packages
	$(_dev_cmd) exec $(EXEC_FLAGS) api ruff format --config pyproject.toml /tests /scripts
	$(_dev_cmd) exec $(EXEC_FLAGS) web npm run format

format-local:
	ruff format --no-cache apps/api packages
	ruff format --no-cache --config apps/api/pyproject.toml tests scripts
	npm --prefix apps/web run format

# --- Demo (dev compose stack, Postgres + MinIO/S3 backed) ---
ingest-demo:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.ingest_demo --config config/portals.yml

ingest-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make ingest-demo-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.ingest_demo --config config/portals.yml --portal $(portal)

full-scan:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.full_scan --config config/portals.yml

full-scan-portal:
	@test -n "$(portal)" || (echo "Usage: make full-scan-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.full_scan --config config/portals.yml --portal $(portal)

normalize-demo:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.normalize_demo --config config/portals.yml --retry-failed

normalize-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make normalize-demo-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.normalize_demo --config config/portals.yml --portal $(portal) --retry-failed

enhance-demo:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.enhance_demo --config config/portals.yml --retry-failed

dedup-demo:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.dedup_demo

dedup-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make dedup-demo-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.dedup_demo --portal $(portal)

dedup-demo-reset:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python -m app.scripts.dedup_demo --reset

# Package demos (filesystem only, no Postgres)
ingest-files-demo:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python /scripts/run_ingestion_demo.py

normalize-files-demo:
	$(_dev_cmd) exec $(EXEC_FLAGS) api python /scripts/run_normalization_demo.py

normalize-files-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make normalize-files-demo-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec $(EXEC_FLAGS) api python /scripts/run_normalization_demo.py --portal $(portal)
