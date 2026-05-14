SHELL := /bin/bash

COMPOSE_DEV := docker compose -f docker-compose.yml -f docker-compose.dev.yml
COMPOSE_PROD := docker compose -f docker-compose.yml -f docker-compose.prod.yml

.PHONY: help env dev-up dev-build dev-down dev-logs prod-up prod-down api-shell web-shell db-migrate db-revision seed test test-api test-web test-integration lint format clean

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
	@echo "  make test                 Run API and web tests"
	@echo "  make test-api             Run API tests"
	@echo "  make test-web             Run web tests"
	@echo "  make test-integration     Run integration tests"
	@echo "  make lint                 Run linters"
	@echo "  make format               Format code"
	@echo "  make clean                Remove containers, volumes, and local cache"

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

test: test-api test-web

test-api:
	$(_dev_cmd) exec api pytest

test-web:
	$(_dev_cmd) exec web npm test

test-integration:
	$(_dev_cmd) exec api pytest /tests/integration

lint:
	$(_dev_cmd) exec api ruff check .
	$(_dev_cmd) exec api mypy app
	$(_dev_cmd) exec web npm run lint

format:
	$(_dev_cmd) exec api ruff format .
	$(_dev_cmd) exec web npm run format

clean:
	$(_dev_cmd) down -v --remove-orphans
	rm -rf apps/web/.next apps/web/node_modules apps/api/.pytest_cache apps/api/.ruff_cache
