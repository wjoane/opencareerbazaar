SHELL := /bin/bash

DC := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

COMPOSE_DEV := $(DC) -f docker-compose.yml -f docker-compose.dev.yml
COMPOSE_PROD := $(DC) -f docker-compose.yml -f docker-compose.prod.yml

.PHONY: help env dev-up dev-build dev-down dev-logs prod-up prod-down api-shell web-shell db-migrate db-revision seed test test-api test-web test-packages test-ingestion test-normalization test-integration lint lint-packages lint-ingestion lint-normalization format clean ingest-demo ingest-demo-portal normalize-demo normalize-demo-portal test-deduplication lint-deduplication dedup-demo dedup-demo-portal dedup-demo-reset ingest-files-demo normalize-files-demo normalize-files-demo-portal

# Local Python interpreter used to run package-level tests/linters. Falls
# back to ``python3`` on PATH when the in-repo virtualenv is missing so
# the targets work both inside and outside the dev container. The path
# is resolved to an absolute one so ``cd packages/...`` subshells can
# still invoke it.
REPO_ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
LOCAL_PY ?= $(shell test -x $(REPO_ROOT)/.venv/bin/python && echo $(REPO_ROOT)/.venv/bin/python || command -v python3)

help:
	@echo "jobfitengine.com developer commands"
	@echo ""
	@echo "Environment:"
	@echo "  make env                  Copy .env-example to .env if missing"
	@echo "  make dev-up               Start development stack"
	@echo "  make dev-build            Build development images"
	@echo "  make dev-down             Stop development stack"
	@echo "  make dev-logs             Tail development logs"
	@echo "  make prod-up              Start production-style stack"
	@echo "  make prod-down            Stop production-style stack"
	@echo ""
	@echo "Shells:"
	@echo "  make api-shell            Open shell in API container"
	@echo "  make web-shell            Open shell in web container"
	@echo ""
	@echo "Database:"
	@echo "  make db-migrate           Run Alembic migrations"
	@echo "  make db-revision msg=...  Create Alembic revision"
	@echo "  make seed                 Seed local development data"
	@echo ""
	@echo "Quality:"
	@echo "  make test                 Run API, web, and package tests"
	@echo "  make test-api             Run API tests"
	@echo "  make test-web             Run web tests"
	@echo "  make test-packages        Run tests for all repo packages"
	@echo "  make test-ingestion       Run ingestion package tests"
	@echo "  make test-normalization   Run normalization package tests"
	@echo "  make test-deduplication   Run deduplication package tests"
	@echo "  make test-integration     Run integration tests"
	@echo "  make lint                 Run linters (API, web, packages)"
	@echo "  make lint-packages        Run linters for all repo packages"
	@echo "  make lint-ingestion       Run ingestion package linters"
	@echo "  make lint-normalization   Run normalization package linters"
	@echo "  make lint-deduplication   Run deduplication package linters"
	@echo "  make format               Format code"
	@echo "  make clean                Remove containers, volumes, and local cache"
	@echo ""
	@echo "Demos (dev compose stack, Postgres + MinIO/S3 backed):"
	@echo "  make ingest-demo                           Scrape enabled portals into Postgres + MinIO via the api container"
	@echo "  make ingest-demo-portal portal=<id>        Same, restricted to one portal"
	@echo "  make normalize-demo                        Drain queued normalizer_jobs and persist canonical rows + dedup_jobs"
	@echo "  make normalize-demo-portal portal=<id>     Same, restricted to one portal"
	@echo "  make dedup-demo                            Drain pending dedup_jobs and assign clusters"
	@echo "  make dedup-demo-portal portal=<id>         Same, restricted to one portal"
	@echo "  make dedup-demo-reset                      Wipe clusters and re-run dedup from scratch"
	@echo ""
	@echo "Package demos (host Python, filesystem only, no Postgres):"
	@echo "  make ingest-files-demo                     Scrape enabled portals into data/raw/ingestion on the host"
	@echo "  make normalize-files-demo                  Normalize raw artifacts from data/raw/ingestion into data/processed/normalization"
	@echo "  make normalize-files-demo-portal portal=<id>  Same, restricted to one portal"

env:
	@test -f .env || cp .env-example .env

_dev_env: env

_dev_cmd = $(COMPOSE_DEV)
_prod_cmd = $(COMPOSE_PROD)

dev-up: _dev_env
	$(_dev_cmd) up -d

dev-build: _dev_env
	$(_dev_cmd) build

dev-down:
	$(_dev_cmd) down

dev-logs:
	$(_dev_cmd) logs -f --tail=200

prod-up: _dev_env
	$(_prod_cmd) up -d --build

prod-down:
	$(_prod_cmd) down

api-shell:
	$(_dev_cmd) exec api bash

web-shell:
	$(_dev_cmd) exec web sh

db-migrate:
	$(_dev_cmd) exec api alembic upgrade head

db-revision:
	@test -n "$(msg)" || (echo "Usage: make db-revision msg='describe change'" && exit 1)
	$(_dev_cmd) exec api alembic revision --autogenerate -m "$(msg)"

seed:
	$(_dev_cmd) exec api python -m app.scripts.seed

test: test-api test-web test-packages

test-api:
	$(_dev_cmd) exec api pytest

test-web:
	$(_dev_cmd) exec web npm test

# Package-level tests run on the host Python so they can be invoked
# without spinning up the dev compose stack. CI is expected to pip
# install each package's dev extras before invoking these targets.
test-packages: test-ingestion test-normalization test-deduplication

test-ingestion:
	cd packages/ingestion && $(LOCAL_PY) -m pytest

test-normalization:
	cd packages/normalization && $(LOCAL_PY) -m pytest

test-integration:
	$(_dev_cmd) exec \
		-e INGESTION_INTEGRATION_TEST=1 \
		-e NORMALIZATION_INTEGRATION_TEST=1 \
		api pytest /tests/integration

lint: lint-packages
	$(_dev_cmd) exec api ruff check .
	$(_dev_cmd) exec api mypy app
	$(_dev_cmd) exec api pylint app tests
	$(_dev_cmd) exec web npm run lint

lint-packages: lint-ingestion lint-normalization lint-deduplication

lint-ingestion:
	cd packages/ingestion && $(LOCAL_PY) -m ruff check .
	cd packages/ingestion && $(LOCAL_PY) -m pylint src/jobfitengine_ingestion tests

lint-normalization:
	cd packages/normalization && $(LOCAL_PY) -m ruff check .
	cd packages/normalization && $(LOCAL_PY) -m pylint src/jobfitengine_normalization tests

format:
	$(_dev_cmd) exec api ruff format .
	$(_dev_cmd) exec web npm run format

clean:
	$(_dev_cmd) down -v --remove-orphans
	rm -rf apps/web/.next apps/web/node_modules apps/api/.pytest_cache apps/api/.ruff_cache

ingest-demo:
	$(_dev_cmd) exec api python -m app.scripts.ingest_demo --config config/portals.example.yml

ingest-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make ingest-demo-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec api python -m app.scripts.ingest_demo --config config/portals.example.yml --portal $(portal)

normalize-demo:
	$(_dev_cmd) exec api python -m app.scripts.normalize_demo --config config/portals.example.yml

normalize-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make normalize-demo-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec api python -m app.scripts.normalize_demo --config config/portals.example.yml --portal $(portal)

test-deduplication:
	cd packages/deduplication && $(LOCAL_PY) -m pytest

lint-deduplication:
	cd packages/deduplication && $(LOCAL_PY) -m ruff check .
	cd packages/deduplication && $(LOCAL_PY) -m pylint src/jobfitengine_deduplication tests

dedup-demo:
	$(_dev_cmd) exec api python -m app.scripts.dedup_demo

dedup-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make dedup-demo-portal portal=lever-palantir" && exit 1)
	$(_dev_cmd) exec api python -m app.scripts.dedup_demo --portal $(portal)

dedup-demo-reset:
	$(_dev_cmd) exec api python -m app.scripts.dedup_demo --reset

# Package-iteration demos: host Python, filesystem-only, no Postgres.
# Useful while iterating on a portal config or scraper driver before
# wiring the change through the Compose stack.
ingest-files-demo:
	$(LOCAL_PY) scripts/run_ingestion_demo.py

normalize-files-demo:
	$(LOCAL_PY) scripts/run_normalization_demo.py

normalize-files-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make normalize-files-demo-portal portal=lever-palantir" && exit 1)
	$(LOCAL_PY) scripts/run_normalization_demo.py --portal $(portal)
