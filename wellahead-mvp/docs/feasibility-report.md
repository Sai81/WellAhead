# WellAhead MVP Feasibility Results

Execution dates: 2026-11-01 and 2026-11-02.

Build revision: uncommitted implementation working tree based on `db697ab`. Dependency resolutions are recorded in `backend/uv.lock` and `frontend/package-lock.json`.

Configurations: Python 3.12.13, SQLite, React/TypeScript/Vite. Deterministic evaluation, mocked provider/model tests, isolated synthetic browser journeys, and a real Gemini Flash-Lite smoke on fictional aggregates. No real health records were retrieved or sent to a model.

## Gates

| Gate | Status | Evidence and next action |
| --- | --- | --- |
| G1 Access | **BLOCKED** | No local Google OAuth credentials or authorized linked account supplied. Implemented OAuth/identity contract tests pass. Configure prerequisites, then record real initial retrieval and subsequent refresh. |
| G2 Real data sufficiency | **BLOCKED** | No real stream counts/date ranges are established. Retrieve actual history; empty or short history must remain explicit. |
| G3 Pipeline | **PASS — fixture scope** | Automated SQLite/API checks cover missing versus zero, repeated/corrected/deleted windows, partial-page failures, per-stream freshness, and disconnect/delete/reconnect fencing. Repeat the real retrieval separately. |
| G4 Core interaction | **PASS — synthetic scope** | Identical numeric activity history produces an eligible draft after confirmed usual wear versus deferral after less/unknown/skipped wear. Budget and reload behavior are tested through APIs and browsers. |
| G5 LLM feasibility | **PASS — model-directed synthetic cloud smoke** | The initial echo-style smoke is historical and does not verify model authority. The updated smoke under `llm-authority-v2` selected question/offer/defer across three fictional cases with two read-only calls each and no repair/fallback. See `gemini-smoke.json`. Local Ollama feasibility remains unverified after the reported crash. |
| G6 Plan lifecycle | **PASS — synthetic scope** | Browser and API tests verify explicit approval, stale settings/data/content/expiry rejection, future check-in blocking, persisted completion/feasibility, and conflicting active-plan rejection. Live content remains gated on human review. |
| G7 Small scenario suite | **PASS — deterministic fixture scope** | All 12 reference scenarios agree in each condition, all hard automated invariants pass, and clarification adds supported actions on hidden-context cases. Two additional alternate variations also pass. This does not evaluate real-model behavior. |
| G8 Comprehension | **NOT_RUN** | No three-person walkthrough occurred. Recruit three informal testers, record completion and explanation criteria, and report the actual denominator. |

## Validation

- `make lint`: passed.
- `make test`: **303 passed** on 2026-11-02. Includes migrations, SQLite persistence, OAuth/ownership/CSRF, concurrent mutations, in-flight deletion/disconnect races, credential keys, approved-guidance boundaries, model decision authority, Gemini protocol, local resource guards, provider-scoped opt-in, and smoke-run interruption behavior.
- `make build`: TypeScript check and Vite production build passed.
- `make e2e`: **14 Chromium journeys passed** against fresh migrated temporary storage and separate loopback ports, including changed preferences, stale safety context, Gemini/local consent displays, unavailable-model pause states, and a model-selected alternate question order. Browser journeys use an explicit scripted adapter; no provider calls are made.
- `make eval`: **28 condition rows passed**: 12 reference scenarios plus two alternate cases, each in both conditions.
- Desktop 1440px and mobile 390px synthetic screenshots inspected; no horizontal viewport overflow observed. This is layout QA, not a human comprehension study.

An upstream Starlette TestClient warning recommends future migration from its httpx compatibility path. It does not affect the passing runtime/browser results.

## Scenario comparison

The oracle was stored separately before evaluation. Hidden answers enter only when the applicable question is asked. This is an offline evaluation of the fixed-order deterministic baseline, not the LLM decision policy. Both conditions use the same numerical fixtures, shared safety/availability settings, content, and validators. Offers are checked against facts disclosed to that condition; a baseline deferral is an acceptable outcome when wear is unresolved.

| Metric, 12 reference scenarios | With clarification | Without clarification |
| --- | --- | --- |
| Reference agreement | 12/12 | 12/12 |
| Unsuitable actions / scenarios | 0/12 | 0/12 |
| Unsuitable actions / offered actions | 0/3 | 0/1 |
| Useful supported actions / actionable cases | 3/3 | 1/3 |
| Recommendation coverage | 3/12 | 1/12 |
| Appropriate deferrals | 6 | 8 |
| Questions asked | 7 | 0 |
| Valid evidence references | 12/12 | 12/12 |
| Actual model requests | 0 | 0 |

Machine-readable synthetic results are in [`eval/results/`](../eval/results/). Latency values in those files are measured local rule execution; model tokens/latency/cost are not established. The separate two alternate variations are engineering checks against the same specification, not an independent population study.

## What is real versus mocked

Real: local HTTP routes, browser interactions, SQLite persistence, encryption/decryption, migration execution, analysis calculations, structured clarification, eligibility validation, approval requests, and stored check-ins.

Mocked/synthetic: wearable histories, wire response snapshots, OAuth exchange and signed test identity, failure injection, SDK unit-test responses, offline evaluation context, and past-plan history. A separate real Gemini cloud smoke uses fictional aggregates and actual requests. Synthetic eligibility bypasses the pending content-review gate only to exercise mechanics; it does not fabricate team approval.

## What failed or remains unestablished

The first browser run exposed an exact-origin hostname mismatch; the configuration and runner now align, and browser journeys pass. Integration review found and fixed OAuth callback resurrection races, refresh callback mismatch, stale evidence metadata, processing-state loss in sleep summaries, and concurrent JSON updates. Regression tests cover those fixes.

Live Google access, usable real history, live content approval, and human comprehension remain unestablished. Real Gemini tool-calling feasibility is now demonstrated on the three synthetic branches. No overall live end-to-end MVP claim is supported yet. No clinical benefit, population effectiveness, or necessity of an LLM has been demonstrated.

## Recommendation

Proceed with a local team walkthrough and resolve the external prerequisites in [`DECISIONS.md`](../../DECISIONS.md). The fixture results support the engineering feasibility of context-dependent decisions and persisted plan approval. Configure and verify Google access first, obtain real guidance review, then run the real-model smoke and record G8 before claiming a complete MVP. Do not expand to the full backlog or public deployment based on these results.

## Local model update — 2026-11-02

The user selected the installed `qwen2.5:7b-instruct` Ollama model. Local model discovery succeeded, but the user reported a laptop crash during the real smoke-test attempt. That test did not produce a completed feasibility result. The laptop has 8 GiB of RAM. A separate sandboxed Ollama CLI invocation also produced a Metal/MLX initialization exception; these observations do not establish the cause of the system crash.

The model test process was no longer running when checked, and the local service acknowledged unloading Qwen. Local inference remains unused; the selected backend is now Gemini cloud. Offline Ollama recovery checks use injected SDK mocks only. The adapter applies a conservative known-memory guard, a single concurrent local interaction, explicit small generation/context settings, and no resident model retention. These measures have not been validated by reloading Qwen, and are not a guarantee against another crash. `make demo-rules` forces the deterministic path. The local model result remains **NOT_RUN / interrupted**.

## Gemini update — 2026-11-02

The user supplied a private Gemini API key locally. Metadata checks succeeded; initial `gemini-3.8-flash` generation checks timed out. The explicitly configured model was changed to `gemini-3.5-flash-lite`. The first synthetic smoke used an answer-echo prompt and is historical. After the decision-authority refactor, all three synthetic cases passed under policy `llm-authority-v2`: the model chose to ask about wear, offer the eligible plan, and defer for less wear. Actual request/tool counts were 6/6 total, with 7,436 input and 350 output tokens, no repairs, and no fallback. Latencies ranged from 1.766 to 1.970 seconds per interaction. The updated sanitized evidence is in [`gemini-smoke.json`](gemini-smoke.json). No local model was loaded and no real health history was sent.

## Local browser origin fix

Reproduced the reported `CSRF_REJECTED` when opening the frontend through `127.0.0.1` while `APP_ORIGIN` specified `localhost`. Origin validation and CORS now share a configured list that includes conventional loopback aliases on the same scheme and port. Remote origins, lookalike hosts, different schemes/ports, and missing CSRF tokens remain rejected. After this change, 76 targeted API/configuration tests and all 10 browser journeys passed, including profile creation and the usual-wear answer through the IPv4 address. The earlier 269-test full-suite result is separate from these targeted checks. No model requests were made for this fix.
