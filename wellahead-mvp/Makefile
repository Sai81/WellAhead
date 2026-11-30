SHELL := /bin/sh
UV_CACHE_DIR ?= /tmp/wellahead-uv-cache
export UV_CACHE_DIR
PYTHON := backend/.venv/bin/python

.PHONY: setup migrate dev demo demo-rules test e2e eval build lint smoke-model

setup:
	cd backend && uv sync --locked
	cd frontend && npm ci --cache /tmp/wellahead-npm-cache

migrate:
	cd backend && .venv/bin/alembic upgrade head

dev: migrate
	$(PYTHON) scripts/dev.py

demo:
	APP_MODE=demo DATABASE_URL= $(MAKE) migrate
	APP_MODE=demo DATABASE_URL= $(PYTHON) scripts/dev.py

demo-rules:
	LLM_BACKEND=disabled $(MAKE) demo

test:
	cd backend && .venv/bin/pytest -q

e2e:
	$(PYTHON) scripts/e2e.py

eval:
	$(PYTHON) eval/run.py --backend deterministic --output var/eval

build:
	cd frontend && npm run build

lint:
	cd backend && .venv/bin/ruff check app tests migrations ../scripts ../eval

smoke-model:
	$(PYTHON) scripts/smoke_model.py
