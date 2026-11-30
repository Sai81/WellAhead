# Gemini cloud model

Gemini runs through Google's API; WellAhead does not load local model weights. Ollama is not contacted when `LLM_BACKEND=gemini`.

## Configure

Set these values in the ignored `wellahead-mvp/.env` file:

```dotenv
LLM_BACKEND=gemini
LLM_MODEL=gemini-3.5-flash-lite
GEMINI_API_KEY=your-private-key
LLM_TIMEOUT_SECONDS=20
```

The model is configurable. The [official model card](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) lists `gemini-3.5-flash-lite` as stable and supports function calling and structured outputs; checked on 2026-11-02. Availability and quota depend on the configured account; the application does not silently substitute a different model. `GEMINI_API_KEY` takes priority over the optional shared `LLM_API_KEY`. Neither key is returned to the browser or written into reports.

Restart `make demo`, open Settings, enable external model processing, and save before reviewing activity. Switching provider, model, or local endpoint invalidates prior model opt-in; consent to local Qwen does not authorize Gemini cloud processing. With model processing disabled or declined, reviews show evidence but do not generate adaptive questions or offers. `make demo-rules` forces that paused behavior regardless of model environment settings.

## Request boundary

The official `google-genai` SDK makes bounded async requests with automatic function execution disabled. The server executes only five approved read-only tools against a minimized owner-scoped snapshot. Both comparison and confirmed-context tools must be called before accepting the final structured decision. The model selects from available choices; no canonical answer is included in the request. Original model content is preserved between turns so function-call signatures are retained.

Each interaction allows at most three response steps, four tool calls, one repair, and the configured overall deadline. Hidden SDK retries are disabled. Unknown questions, candidates, evidence, fields, or conflicting reasons fail validation; a failed decision pauses the review without a deterministic substitute. The model cannot create or approve a plan. Provider errors expose fixed categories such as authentication, quota, or model-not-found; raw exceptions and credentials are not logged.

Only aggregate comparisons and structured context are sent. Raw histories, account identifiers, names, credentials, and exact measurement dates are excluded. These minimized health summaries are still sensitive and external processing requires current opt-in.

## Synthetic verification

Routine tests use injected SDK responses and never call Gemini. A deliberate real test can use:

```sh
ALLOW_MODEL_SMOKE=yes backend/.venv/bin/python scripts/smoke_model.py --case all
```

The three fictional cases cover unresolved wear, eligible usual-wear context, and lower device wear. The report validates the model's actual strategy against hard constraints; its reference outcome is kept outside the prompt. Testing stops at the first invalid/fallback case. An atomic sanitized report in ignored `var/model-smoke.json` records actual request/tool counts, tokens, duration, and each case's outcome. Partial success is NOT_RUN. A configured key or passing mocks alone does not establish real model feasibility.

Implementation references: [function calling](https://ai.google.dev/gemini-api/docs/generate-content/function-calling), [generation API](https://ai.google.dev/api/generate-content).

## Verified result — 2026-11-02

An earlier smoke passed under the answer-echo policy; its timings and tokens are historical. The current `llm-authority-v2` smoke also passed all three fictional cases: Gemini selected a wear question, an eligible offer, and a less-wear deferral. Each used two required tool calls, with no repair or fallback. See the updated [`smoke report`](gemini-smoke.json) for sanitized timings and token totals.

The sanitized [smoke report](gemini-smoke.json) contains no prompts, keys, real records, or account identifiers. An earlier `gemini-3.8-flash` check timed out; the configured model was explicitly changed to Flash-Lite rather than silently substituted by the adapter. This result establishes bounded SDK/tool feasibility on fictional aggregates, not access to real wearable history, the necessity of an LLM, or health benefit.
