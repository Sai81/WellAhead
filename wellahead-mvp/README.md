# WellAhead MVP

A local feasibility prototype for reviewing **recorded steps**, asking up to two structured context questions, and explicitly approving one small three-day habit. Sleep is displayed to verify the connection. The scope and acceptance criteria are in [the MVP specification](../docs/wellahead-mvp-spec.md).

## Run the synthetic demo

Prerequisites: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 22+, and npm.

```sh
cd wellahead-mvp
make setup
make demo
```

Open **http://localhost:5173**. Confirm adult participation, select a fictional profile, and click **Review my activity**. Profile A: answer usual wear, then busy week; inspect evidence, create a draft, and explicitly approve. Profile B: answer less wear; the same measurements produce a deferral. A profile describes the fictional context to supply; hidden answers are never injected into the workflow.

The banner remains visible throughout. Demo mode uses `var/demo.db`, cannot connect to Google, and enables fictional plan mechanics with an explicit notice that the content has **not** received team review. Each selected profile gets an isolated user. With Gemini configured, the model selects among validated questions, offers, summaries, and deferrals; local synthetic browser tests use a visibly labeled scripted adapter.

For immediate follow-up, use **Load fictional past plan** on the plan screen. Cancel any active plan first. Record completion and practicality, then reload. Future items remain unavailable until their scheduled time in every mode.

## Local live configuration

Copy `.env.example` to `.env`, then fill in credentials locally. Never commit them.

```sh
cp .env.example .env
backend/.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
make dev
```

Store the generated key once as `TOKEN_ENCRYPTION_KEY`; keep it separate from SQLite and retain it across restarts. `APP_MODE=live` is the default. `DATABASE_URL` can stay blank; explicit SQLite filenames must match the mode (`live.db`, `demo.db`, `test.db`). Local development accepts `localhost`, `127.0.0.1`, and `[::1]` origins on the configured scheme and ports. Other ports and remote origins remain restricted to the configured values. The default server binds IPv4; both http://localhost:5173 and http://127.0.0.1:5173 work.

Google access requires a Cloud project eligible for Google Health API, a web OAuth client with the exact callback `http://localhost:8000/api/v1/auth/callback`, a testing consent configuration, the intended test user, a linked Google Health account, and read-only activity/sleep grants. A successful Google login does not establish access to health records. Read [provider-access.md](docs/provider-access.md) for verified documentation links and current blockers.

Live guidance is intentionally disabled until the team checks the seed principles in `content/guidance.json` and records `review_status: approved`, a real `reviewer`, and `reviewed_at`. The 5/10-minute choices and three-day period are prototype parameters. Record decisions in [DECISIONS.md](../DECISIONS.md).

## Commands

| Command | Purpose |
| --- | --- |
| `make setup` | Install locked Python and frontend dependencies. |
| `make migrate` | Apply Alembic migrations to the configured mode database. |
| `make dev` | Migrate, then run FastAPI on loopback port 8000 and Vite on 5173. |
| `make demo` | Run a separate synthetic database, with Google disabled. |
| `make test` | Run domain, provider, API, persistence and security checks with scripted model responses. |
| `make lint` | Check Python code with Ruff. |
| `make e2e` | Launch isolated temporary demo servers and run browser journeys. |
| `make eval` | Export offline condition results to `var/eval/results.csv` and `.json`. |
| `make build` | Type-check and build frontend assets; FastAPI then serves them locally. |

Before the first browser run, execute `cd frontend && npx playwright install chromium`. CI installs browser system dependencies as well. E2E tests use fictional data only and disable recordings.

Both development processes stop on Ctrl+C. For the built same-origin demo, run `make build`, migrate with `APP_MODE=demo DATABASE_URL= make migrate`, then run from `backend/`: `APP_MODE=demo DATABASE_URL= APP_ORIGIN=http://localhost:8000 .venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log`. Open http://localhost:8000. Do not publicly deploy this prototype.

## Model processing

The selected backend is **Gemini cloud**, configured as `LLM_BACKEND=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, and a private `GEMINI_API_KEY` in `.env`. Restart the application, opt in to external processing under Settings, and save before reviewing activity. Gemini does not load a model on the laptop. Read [Gemini setup and request limits](docs/gemini.md). `make demo-rules` disables model requests; reviews then show evidence without adaptive questions or offers.

The previous local `qwen2.5:7b-instruct` test was interrupted by a reported laptop crash. The laptop has 8 GiB of RAM; the crash cause has not been established. Qwen was unloaded and Ollama remains unused with the selected Gemini backend.

The optional Ollama adapter is implemented and tested with mocked responses. It uses local tools and structured decisions without an API key. Its conservative application guard blocks model loading on machines with unknown memory or less than 16 GiB of RAM. A larger-memory machine and smaller context/output settings do not guarantee that this model will run reliably. No model was substituted, downloaded, or reloaded during recovery. See [local model notes](docs/ollama.md).

The OpenAI adapter remains optional and requires `LLM_BACKEND=openai`, an explicit `LLM_MODEL`, `LLM_API_KEY`, and user opt-in. Requests contain minimized aggregate facts and structured context. No account IDs, credentials, raw histories, names, or precise measurement dates enter prompts. The model selects a permitted workflow decision; the server validates it and the model cannot activate a plan. Saved decisions are reused for identical inputs. Opt-in is bound to the configured provider/model, so prior local consent does not carry over to cloud processing. See [the decision-flow description](docs/llm-decision-flow.md).

Real-model smoke tests require an explicit local request:

```sh
ALLOW_MODEL_SMOKE=yes make smoke-model
```

This uses the configured backend. Gemini sends fictional requests to the cloud; it does not load local weights. Do not use an Ollama smoke to reproduce the laptop crash: that backend remains blocked by the memory guard on this machine. The default smoke checks one synthetic question case; all three branches require `--case all` through the script CLI. It stops on the first failed/fallback case and saves sanitized partial results in ignored `var/model-smoke.json`; a partial run cannot pass the complete model gate. Mocked tests and offline evaluations do not pass that gate. No real provider/model smoke test runs in routine CI.

## Implementation boundaries

`backend/app/` separates OAuth/provider adapters, atomic synchronization, deterministic measurement analysis, model-directed workflow selection, planning, and owner-scoped API routes. SQLAlchemy/Alembic persist sessions, records, frozen evidence and plans. The backend alone handles encrypted tokens. A single process performs optional hourly live refresh; this has no always-on guarantee.

Missing values remain null. Complete authoritative windows replace old records; partial failures retain prior values and timestamps. Separate steps/sleep freshness, connection-generation fencing, CSRF checks, explicit approval, revision checks, and per-user queries protect the lifecycle. Disconnect invalidates in-flight work and attempts token revocation. Local deletion purges application rows; it does not promise forensic erasure of storage or backups.

See [feasibility-report.md](docs/feasibility-report.md) and [demo-script.md](docs/demo-script.md) for actual check results and remaining human/external gates.
