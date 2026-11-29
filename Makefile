# Thin wrapper so CI and developers run the same commands.
# Requires: uv (https://docs.astral.sh/uv/), Docker (for the database), make.

UV      ?= uv
BACKEND := backend
COMPOSE ?= docker compose

.DEFAULT_GOAL := help
.PHONY: help bootstrap lint fmt typecheck arch test test-unit test-integration check up down migrate seed run worker token ui-install ui ui-build ui-lint ui-test openapi ops-validate stack-up stack-down stack-seed stack-logs smoke backup restore-check clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

bootstrap: ## Create .env from the example and install backend dependencies (Python 3.12)
	@test -f .env || cp .env.example .env
	cd $(BACKEND) && $(UV) sync --frozen

lint: ## Ruff lint and format check
	cd $(BACKEND) && $(UV) run ruff check . && $(UV) run ruff format --check .

fmt: ## Apply ruff fixes and formatting
	cd $(BACKEND) && $(UV) run ruff check --fix . && $(UV) run ruff format .

typecheck: ## mypy in strict mode
	cd $(BACKEND) && $(UV) run mypy

arch: ## Enforce module boundaries and domain purity (import-linter)
	cd $(BACKEND) && $(UV) run lint-imports

test: ## All tests with coverage gate
	cd $(BACKEND) && $(UV) run pytest

test-unit: ## Fast tests that need no database
	cd $(BACKEND) && $(UV) run pytest -m "not integration" --no-cov

test-integration: ## Tests that use a database (set TEST_DATABASE_URL for PostgreSQL)
	cd $(BACKEND) && $(UV) run pytest -m integration --no-cov

check: lint typecheck arch test ## Everything CI runs for the backend

up: ## Start local PostgreSQL
	$(COMPOSE) up -d --wait db

down: ## Stop local services
	$(COMPOSE) down

migrate: ## Apply database migrations
	cd $(BACKEND) && $(UV) run alembic upgrade head

seed: ## Load the sample data from data/seed (idempotent)
	cd $(BACKEND) && $(UV) run python -m mlops.seed --data-dir ../data/seed

run: ## Start the API on http://localhost:8000 (reload on change)
	cd $(BACKEND) && $(UV) run uvicorn mlops.main:app --reload

SUBJECT ?= alice
ROLES ?= admin

worker: ## Start the deployment worker (run alongside `make run`; start several to scale out)
	cd $(BACKEND) && $(UV) run python -m mlops.worker

token: ## Print a development bearer token (make token SUBJECT=bob ROLES=approver)
	@cd $(BACKEND) && $(UV) run python -m mlops.devtoken --subject $(SUBJECT) --roles $(ROLES)

ui-install: ## Install the frontend dependencies from the lockfile
	cd frontend && NG_CLI_ANALYTICS=false npm ci

ui: ## Start the Angular UI on http://localhost:4200 (proxies /api to the API on :8000)
	cd frontend && NG_CLI_ANALYTICS=false npm start

ui-build: ## Production build of the UI
	cd frontend && NG_CLI_ANALYTICS=false npm run build

ui-lint: ## Lint and format-check the frontend
	cd frontend && npm run lint && npm run format:check

ui-test: ## Frontend unit tests (single run)
	cd frontend && NG_CLI_ANALYTICS=false npm test -- --watch=false

openapi: ## Regenerate docs/openapi.json and the UI's typed client from the backend
	cd $(BACKEND) && $(UV) run python -m mlops.export_openapi ../docs/openapi.json
	cd frontend && NG_CLI_ANALYTICS=false npm run api:types && npx prettier --write src/app/api/schema.d.ts

ops-validate: ## Validate the Kubernetes manifests and the Prometheus alert rules (needs Docker)
	scripts/validate_ops.sh

stack-up: ## Build and start the whole system in containers (UI on http://localhost:8080)
	$(COMPOSE) up -d --build --wait

stack-down: ## Stop the containers (add VOLUMES=1 to delete the database too)
	$(COMPOSE) down $(if $(VOLUMES),-v,)

stack-seed: ## Load the sample data into the running stack
	$(COMPOSE) --profile seed run --rm seed

stack-logs: ## Follow the logs of the API, worker and web containers
	$(COMPOSE) logs -f --tail=100 api worker web

smoke: ## Run the acceptance scenario against the running stack
	python3 scripts/smoke_test.py

backup: ## Dump the database to backups/ (custom format, restorable with pg_restore)
	@mkdir -p backups
	@file=backups/mlops-$$(date -u +%Y%m%dT%H%M%SZ).dump; \
	$(COMPOSE) exec -T db sh -c 'pg_dump -U "$$POSTGRES_USER" -Fc "$$POSTGRES_DB"' > $$file && \
	echo "wrote $$file ($$(wc -c < $$file) bytes)"

restore-check: ## Prove a backup restores: load FILE into a scratch database and count rows
	@test -n "$(FILE)" || { echo "usage: make restore-check FILE=backups/<name>.dump"; exit 2; }
	scripts/restore_check.sh $(FILE)

clean: ## Remove caches and build artefacts
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -rf $(BACKEND)/.pytest_cache $(BACKEND)/.mypy_cache $(BACKEND)/.ruff_cache $(BACKEND)/.coverage $(BACKEND)/htmlcov
