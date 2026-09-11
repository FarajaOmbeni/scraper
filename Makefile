.PHONY: install lint typecheck test verify web-install web-lint web-test web-typecheck web-build db-up db-down migrate parse-fixture image-build image-check tf-fmt tf-validate

install:
	python3 -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install -e '.[dev]'
	npm ci --prefix apps/web

lint:
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .

typecheck:
	.venv/bin/pyright

test:
	.venv/bin/pytest --cov=jumia_scraper --cov-report=term-missing

verify: lint typecheck test web-lint web-test web-typecheck web-build

web-install:
	npm ci --prefix apps/web

web-lint:
	npm run lint --prefix apps/web

web-test:
	npm run test --prefix apps/web

web-typecheck:
	npm run typecheck --prefix apps/web

web-build:
	npm run build --prefix apps/web

db-up:
	docker compose up -d postgres

db-down:
	docker compose down

migrate:
	.venv/bin/alembic upgrade head

parse-fixture:
	.venv/bin/market-crawler parse-fixture workers/crawler/tests/fixtures/jumia_product.html

image-build:
	docker build --platform linux/amd64 --tag jumia-crawler:local .

image-check: image-build
	docker run --rm jumia-crawler:local --help

tf-fmt:
	docker run --rm -v "$(CURDIR)/infra/terraform:/workspace" -w /workspace hashicorp/terraform:1.13 fmt -check -recursive

tf-validate:
	docker run --rm -v "$(CURDIR)/infra/terraform:/workspace" -w /workspace hashicorp/terraform:1.13 init -backend=false
	docker run --rm -v "$(CURDIR)/infra/terraform:/workspace" -w /workspace hashicorp/terraform:1.13 validate
