# Repository Guidelines

## Project Structure & Module Organization

This repository is currently specification-only. `README.md` is a placeholder; `docs/wellahead-mvp-spec.md` defines the WellAhead feasibility MVP and its acceptance criteria. Read the specification before implementation. Its referenced full implementation plan is not currently present.

Create application code in a dedicated `wellahead-mvp/` directory, following the proposed layout:

- `backend/app/`: FastAPI services for provider access, synchronization, analysis, workflow, and planning.
- `backend/tests/`: Python unit and integration tests.
- `frontend/src/`: React, TypeScript, and styling.
- `content/`: curated actions, guidance, and questions.
- `fixtures/` and `eval/`: synthetic provider data and scenario comparisons.
- `docs/`: access evidence, feasibility results, and demo instructions.
- `var/`: ignored databases, reports, and temporary artifacts.

## Build, Test, and Development Commands

No build scripts, dependency manifests, or runnable tests exist yet. The specification requires these Make targets in the application directory; implement them and document exact prerequisites in its README:

- `make setup`: install dependencies.
- `make migrate`: apply database migrations.
- `make dev`: start local development servers.
- `make demo`: run with an isolated synthetic database.
- `make test` / `make e2e`: run automated checks / browser journeys.
- `make eval`: compare clarification conditions using offline fixtures.
- `make build`: build the application for a local demo.

## Coding Style & Naming Conventions

The planned stack is Python 3.12+, FastAPI, Pydantic v2, SQLite/SQLAlchemy, and React/TypeScript/Vite. Use four-space Python indentation, `snake_case` modules/functions, and `PascalCase` classes and React components. Keep provider wire schemas behind the provider adapter. No formatter or linter is configured; document tooling when introduced and commit dependency lockfiles.

## Testing Guidelines

Use pytest with HTTP mocks and a few Playwright journeys. Name Python tests `test_*.py`. Routine tests must use fake providers/models and an injected clock. Cover missing-versus-zero data, corrections, partial failures, ownership, clarification, and explicit plan approval. No coverage percentage is established; use the specification's acceptance tests as the checklist.

## Commit & Pull Request Guidelines

History contains only `Create README.md`, so no established commit convention exists. Use concise imperative subjects. Keep each implementation slice reviewable. PRs should describe behavior, link relevant issues or specification sections, report checks and blockers, and include screenshots for UI changes.

## Security & Configuration

Never commit credentials, health records, `.env`, or databases. Isolate live/demo/test data, label synthetic demonstrations, and require consent before external model processing. Keep real-account smoke tests outside routine CI.
