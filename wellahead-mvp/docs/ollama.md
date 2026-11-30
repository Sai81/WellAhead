# Local Ollama model: recovery state

The user reported that the real local-model trial crashed the laptop. Installed RAM was confirmed as 8 GiB. The Qwen model has been unloaded and local Ollama smoke work stopped. The configured cloud backend does not load this local model. Do not restart local inference or load a model as part of recovery.

The selected model remains `qwen2.5:7b-instruct`. No smaller model has been substituted. Ollama support does not require an OpenAI API key, but installing or configuring a model does not demonstrate that this machine can run it safely.

## Conservative resource guard

Before constructing a real Ollama client, the application checks installed memory through local operating-system information. Unknown memory or less than 16 GiB produces `MODEL_RESOURCE_LIMIT` without contacting Ollama or loading a model. The 16 GiB threshold is a conservative application restriction, not a hardware guarantee or an estimate of available memory. Passing it does not establish that a 7B model is safe under current memory pressure.

The Ollama adapter limits context/output work, uses bounded execution options, and allows at most four tool calls and three response steps with one repair attempt. Those limits do not make a 7B model safe on an 8 GiB laptop. A resource block or model failure pauses the review; the application does not substitute a Python-selected question or offer.

## Opt-in smoke controls

The smoke script requires the existing explicit `ALLOW_MODEL_SMOKE=yes` opt-in. Its CLI now defaults to only `--case unresolved_wear`. The other individual choices are `--case usual_wear_busy_week` and `--case less_device_wear`; `--case all` explicitly selects all three. These options describe future authorized testing, not instructions to restart inference during recovery.

The script stops immediately after the first fallback, invalid result, timeout, or other failed case. A single successful case leaves the overall real-model gate `NOT_RUN`. Only actual validated tool use and structured decisions in all three branches can produce `PASS`. A matching deterministic fallback cannot pass.

Progress is saved atomically before inference and after each completed case in the ignored `var/model-smoke.json`. The report records UTC execution time, sanitized configuration, named outcomes, bounded metrics, and skipped/pending cases. It excludes prompts, raw histories, credentials, internal evidence IDs, and account identifiers. Interrupted or partial testing must not be reported as a complete model-feasibility success.

## Configuration and authority

The disabled default needs no model service. If future testing is separately authorized on suitable hardware, the configurable fields are `LLM_BACKEND`, `LLM_MODEL`, `OLLAMA_BASE_URL`, and `LLM_TIMEOUT_SECONDS`. The default local endpoint is `http://127.0.0.1:11434`; only loopback HTTP(S) origins are accepted. Remote hosts, URL credentials, paths, queries, fragments, and redirects are blocked. The maximum configured overall timeout is 300 seconds.

Tools read only a minimized assessment snapshot. They cannot change records or activate plans; the server validates questions, evidence, eligible candidates, and safety. Synthetic smoke plan mechanics do not approve live guidance. Team review and the separate Google Health access gate remain outstanding.

The official [Ollama tool-calling documentation](https://docs.ollama.com/capabilities/tool-calling) and [chat API reference](https://docs.ollama.com/api/chat) describe the native interface. This recovery change was implemented offline; it does not constitute a new inference result.
