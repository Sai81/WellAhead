# Repository Guidelines

## Project Structure & Module Organization

The team implementation lives in `wellahead-app/` with Flask, Pydantic, SQLite, and React/TypeScript/Vite. Read its [README](wellahead-app/README.md) and [integration contracts](wellahead-app/docs/integration-contracts.md) before changing the shared data interfaces.

The original FastAPI feasibility MVP lives in `wellahead-mvp/`. Its specification and acceptance criteria are in `docs/wellahead-mvp-spec.md`. Its layout is:

- `backend/app/`: FastAPI services for provider access, synchronization, analysis, workflow, and planning.
- `backend/tests/`: Python unit and integration tests.
- `frontend/src/`: React, TypeScript, and styling.
- `content/`: curated actions, guidance, and questions.
- `fixtures/` and `eval/`: synthetic provider data and scenario comparisons.
- `docs/`: access evidence, feasibility results, and demo instructions.
- `var/`: ignored databases, reports, and temporary artifacts.

## Build, Test, and Development Commands

From `wellahead-app/`, run `make setup`, then `make dev-api` and `make dev-web` in separate terminals. Run `make lint test build e2e` to verify changes. The feasibility MVP has its own Make targets:

- `make setup`: install dependencies.
- `make migrate`: apply database migrations.
- `make dev`: start local development servers.
- `make demo`: run with an isolated synthetic database.
- `make test` / `make e2e`: run automated checks / browser journeys.
- `make eval`: compare clarification conditions using offline fixtures.
- `make build`: build the application for a local demo.

## Coding Style & Naming Conventions

Use four-space Python indentation, `snake_case` modules/functions, and `PascalCase` classes and React components. Keep provider wire schemas behind the provider adapter. Run Ruff for Flask code and commit dependency lockfiles.

## Testing Guidelines

Use pytest with HTTP mocks and a few Playwright journeys. Name Python tests `test_*.py`. Routine tests must use fake providers/models and an injected clock. Cover missing-versus-zero data, corrections, partial failures, ownership, clarification, and explicit plan approval. No coverage percentage is established; use the specification's acceptance tests as the checklist.

## Commit & Pull Request Guidelines

Use concise imperative subjects. Keep each implementation slice reviewable. PRs should describe behavior, link relevant issues or specification sections, report checks and blockers, and include screenshots for UI changes.

## Security & Configuration

Never commit credentials, health records, `.env`, or databases. Isolate live/demo/test data, label synthetic demonstrations, and require consent before external model processing. Keep real-account smoke tests outside routine CI.
