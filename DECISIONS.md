# Decisions Awaiting Contributor Input

Implementation continues with the reversible defaults below. Fill in **Answer** when ready; do not put secrets in this file.

## D01 — Google Health access prerequisites

- **Question:** Which Google Cloud OAuth client and linked Google Health test account should the local application use? Has the project been granted the required API access?
- **Default:** Live access remains BLOCKED without locally configured credentials and an actual consent/retrieval test. Continue isolated synthetic implementation.
- **Answer:** _Pending — configure secrets locally; record only sanitized access results here._

## D02 — Model provider and model

- **Question:** Which model/account and request budget should be used for the real smoke test?
- **Default:** Implement an OpenAI SDK adapter with an explicitly configured model. External calls stay disabled until credentials, a model ID, and user consent are supplied. Deterministic fallback remains available.
- **Answer:** Use the user's installed Qwen 2.5 7B through local Ollama. Confirmed tag: `qwen2.5:7b-instruct`, loopback endpoint `http://127.0.0.1:11434`. No cloud API key is required. Keep the bounded tools, server validation, and deterministic fallback. Configure a 120-second local cold-load timeout; actual smoke-test evidence is recorded separately.

- **Incident update, 2026-11-02:** The user reported a laptop crash during the real-model test. The test process is no longer running; Ollama acknowledged unloading Qwen. `.env` and `.env.example` now set `LLM_BACKEND=disabled`. No further inference is authorized by the ongoing recovery work. Do not report the model gate as passed. Establish the crash cause and resource limits before proposing a restart; do not automatically substitute or download another model.

- **Current choice, 2026-11-02:** The user has a Gemini API key and is switching to Gemini cloud processing. Configure `LLM_BACKEND=gemini`, `LLM_MODEL=gemini-3.8-flash` (configurable stable model from the official model catalog checked today), and the private `GEMINI_API_KEY`. Ollama remains unused. Existing local-model consent does not carry over to a cloud provider; use the explicit Settings opt-in. Actual Gemini feasibility remains unverified until a key is configured and a synthetic smoke test succeeds.

- **Verified choice, 2026-11-02:** `gemini-3.8-flash` generation checks timed out despite successful key/model metadata checks. Selected the documented low-latency `gemini-3.5-flash-lite` instead and updated both environment files. The initial synthetic smoke passed under the old answer-echo policy; that result is historical only. See the current-policy result in `wellahead-mvp/docs/gemini-smoke.json`. The private key stays in `.env`. No further local inference was attempted.

## D08 — LLM is the workflow decision maker

- **Question:** Should Python choose the next question or activity offer before asking the model?
- **Answer (user, 2026-11-02):** No. The LLM must make the workflow decision. Keep behavior repeatable, but achieve that through validated model decisions.
- **Implementation:** Send measured facts and the valid choice set; do not include a preselected/canonical answer. Persist and reuse a validated choice for identical facts and model/policy versions. Python remains responsible for numerical analysis, eligibility constraints, consent, safety, ownership, schema validation, explanations, and approval enforcement. If a model decision is unavailable or invalid, pause without a Python-selected adaptive fallback.
- **Verification:** Gemini 3.5 Flash-Lite passed all three fictional cases with the `llm-authority-v2` policy. It selected a wear question, an eligible plan offer, and a deferral; each used both required read-only tools, passed decision validation, and required no repair or fallback. Sanitized metrics are in `wellahead-mvp/docs/gemini-smoke.json`.

## D03 — Team review of action guidance

- **Question:** Who will review the curated CDC principle and approve its use for live recommendations?
- **Default:** Live action content remains unreviewed and cannot produce a plan. An explicitly labeled synthetic-only eligibility override can exercise the demo/test lifecycle; it does not mark content reviewed or imply human approval.
- **Answer:** Chill about this bro

## D04 — Local evening boundary

- **Question:** Is 18:00 local time an acceptable prototype definition of evening for the “evenings impractical” answer?
- **Default:** Use the explicit 18:00 boundary from the specification and show it in the interface; availability can be corrected.
- **Answer:** Yes

## D06 — Skipping practical context

- **Question:** Should skipping the practical-barrier question block an otherwise eligible plan?
- **Default:** Preserve the missing context as a limitation. The specification makes unresolved wear blocking; practical-context skip can still allow a plan when confirmed wear, safety, willingness, and all supplied slots establish eligibility.
- **Answer:** Default

## D07 — Ambiguous local times

- **Question:** How should availability during repeated or nonexistent daylight-saving wall times be resolved?
- **Default:** Reject ambiguous/nonexistent times and ask for a different interval rather than guessing a UTC offset.
- **Answer:** Default

## D05 — Missing full implementation plan

- **Question:** Should the referenced `wellahead-implementation-plan.md` be supplied later?
- **Default:** The available MVP specification governs scope. Do not implement the absent full backlog.
- **Answer:** Added docs/wellahead-implementation-plan.md
