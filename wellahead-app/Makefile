.PHONY: setup dev-api dev-web test lint build e2e

setup:
	cd backend && uv sync --locked
	cd frontend && npm ci

dev-api:
	cd backend && uv run --locked python -m app.dev

dev-web:
	cd frontend && npm run dev

test:
	cd backend && uv run --locked pytest

lint:
	cd backend && uv run --locked ruff check app tests

build:
	cd frontend && npm run build

e2e:
	cd frontend && npm run test:e2e
