# WellAhead: Technical Implementation Plan

Status: implementation specification; no application or API access has been verified by writing this document.

Audience: Codex, Claude Code, and the student development team.

Scope: a six-week research prototype for adult university students, with Google Health API synchronization as a required feature.

Calendar scope update (2026-11-02): read-only primary Google Calendar availability is also required. This updates the specification, not the application's implementation status.

## 1. Product contract

Build a local-first web application that connects Fitbit sleep/activity records and upcoming Google Calendar availability to contextual clarification, one short habit plan, and follow-up. A three-day plan means a three-day trial of one ordinary sleep or movement habit, not a treatment or an efficacy claim.

The core research question is: **Does targeted clarification reduce unsuitable recommendations compared with the same assistant without clarification?**

Required user journey:

1. Authenticate and connect Google Health.
2. Retrieve historical Fitbit-compatible sleep and activity data.
3. Inspect a dated observation about recorded patterns.
4. Answer at most two targeted clarification questions, or skip them.
5. Inspect the evidence and any change in interpretation.
6. Choose a supported habit and available time.
7. Explicitly approve a three-day plan.
8. Record completion and barriers; review observed outcomes without causal claims.
9. Receive an optional in-app prompt when a new commitment conflicts with an active plan.
10. With proactive support enabled, review an upcoming busy day alongside recent wearable context, confirm anticipated demands, and choose a feasible adjustment before the day begins. Calendar scheduled time is not a stress measurement or validated forecast.

Definition of a successful demo: real authorized data flows from the API into storage, analysis, an evidence-backed assessment, clarification, a validated plan, and follow-up. A separate labeled synthetic scenario demonstrates a different outcome or deferral. The demo also shows a recoverable failure.

Non-goals: diagnosis, disease or burnout prediction, medication advice, readiness scores, sleep restriction, vigorous exercise prescriptions, emergency monitoring, automatic calendar changes, native mobile apps, multi-agent orchestration, unrestricted generated code, open-web retrieval at runtime, and public production deployment.

## 2. Development rules for the implementing coding agent

- Inspect the destination repository and its AGENTS.md before editing. Create a dedicated application directory if starting from this parent workspace; do not modify unrelated projects.
- Implement in the order in section 20. Finish each vertical slice and its acceptance checks before expanding scope.
- Keep real Google Health integration mandatory. Fixtures unblock development but do not satisfy live integration acceptance.
- Distinguish verified provider behavior, prototype defaults, and unresolved access requirements. Record findings in `docs/provider-contract.md`.
- Resolve supported dependency versions at initialization and commit lockfiles. Do not assume this document pins current releases.
- Do not fabricate provider fields, API responses, guidance citations, evaluation results, or evidence of clinical review.
- Use a clock abstraction, provider interfaces, and dependency injection. Tests must not require real health data, Google credentials, or paid model calls.
- Do not publish, deploy, send messages, or commit personal health records as part of implementing this plan.
- This specification authorizes development decisions, not adding infrastructure outside the stated scope.

## 3. Architecture and technology decisions

Use a modular monolith. Run one backend process for the local prototype; it owns the scheduler and SQLite writes. Keep health data and OAuth credentials on the backend.

| Component | Decision |
|---|---|
| Frontend | React, TypeScript, Vite, React Router, TanStack Query |
| Forms and validation | React Hook Form plus Zod; backend Pydantic remains authoritative |
| Charts | Recharts; always include text/table alternatives |
| Backend | Python 3.12+, FastAPI, Pydantic v2 |
| Persistence | SQLAlchemy 2, Alembic, SQLite with foreign keys, WAL, and busy timeout |
| HTTP integration | httpx; maintained OAuth/OIDC library such as Authlib |
| Sensitive credential storage | Authenticated encryption through cryptography; key provided outside the database |
| Analysis | Small pure functions; NumPy/pandas only where useful |
| Retrieval | Versioned curated guidance files and metadata/tag filtering; optional SQLite FTS5 for check-ins |
| Agent | Explicit state machine plus one configurable LLM adapter supporting tool calls and structured output |
| Background work | Durable SQLite jobs consumed by a single asynchronous worker; no Celery/Redis |
| Tests | pytest, HTTP mocks, Vitest, Testing Library, Playwright |
| Reproducibility | uv lockfile, npm lockfile, Makefile, synthetic fixtures |

```mermaid
flowchart TD
    UI[React interface] --> API[FastAPI and session authorization]
    API --> DB[(SQLite)]
    Worker[Single durable job worker] --> Google[Google Health API]
    Worker --> Calendar[Google Calendar FreeBusy API]
    Worker --> Normalize[Provider normalization]
    Normalize --> DB
    API --> Analysis[Deterministic analysis and quality checks]
    Analysis --> Workflow[Clarification state machine]
    DB --> Analysis
    Guides[Reviewed guidance and action files] --> Workflow
    Workflow --> LLM[Bounded LLM adapter]
    Workflow --> Validator[Evidence, safety and plan validators]
    Validator --> DB
    Validator --> UI
```

Data path and reasoning path remain separate. Synchronization must work when the model is unavailable; viewing existing plans must work when Google is unavailable.

## 4. Repository layout

```text
wellahead/
  README.md
  Makefile
  .env.example
  .gitignore
  apps/
    api/
      pyproject.toml
      uv.lock
      alembic.ini
      migrations/
      src/wellahead/
        main.py
        config.py
        db.py
        clock.py
        auth/                 # sessions, OIDC, CSRF, account binding
        providers/
          base.py
          google_health.py
          google_calendar.py
          google_schemas.py
          fixtures.py
          imports.py
        sync/                 # durable jobs, staging, promotion, retries
        records/              # normalization and metric materialization
        analysis/             # windows, summaries, change rules, quality
        checkins/
        memory/
        guidance/             # file validation and retrieval
        agent/                # schemas, tools, state machine, prompts
        safety/               # routing and output/action gates
        planning/             # candidate generation, constraints, follow-up
        evidence/             # immutable snapshots and access checks
        notifications/
        privacy/
        routes/
      tests/
        unit/
        integration/
        contracts/
    web/
      package.json
      package-lock.json
      src/
        api/                  # generated OpenAPI types and request wrapper
        components/
        pages/
        features/
      tests/
  content/
    guidance/
    actions/
    questions.yaml
    safety_responses.yaml
  eval/
    schemas/
    development/
    heldout/
    run_eval.py
    score_eval.py
    annotations.example.csv
  fixtures/
    provider/                 # synthetic provider-shaped JSON only
    imports/
    scenarios/
  docs/
    provider-contract.md
    architecture.md
    evaluation-protocol.md
    data-dictionary.md
    demo-script.md
    decisions/
  var/                        # ignored: database, temporary files, local outputs
```

Generate frontend API types from FastAPI OpenAPI after contracts stabilize. Avoid maintaining conflicting handwritten copies.

## 5. Runtime configuration

Create typed settings with startup validation:

```dotenv
APP_ENV=development
APP_ORIGIN=http://localhost:5173
API_ORIGIN=http://localhost:8000
DATABASE_URL=sqlite:///./var/wellahead.db
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/google/callback
TOKEN_ENCRYPTION_KEY=
LLM_BACKEND=disabled
LLM_MODEL=
LLM_API_KEY=
ENABLE_LLM_DATA_SHARING=false
ENABLE_DEMO_MODE=false
SYNC_INTERVAL_SECONDS=3600
SYNC_LOOKBACK_DAYS=7
INITIAL_HISTORY_DAYS=35
FULL_REFRESH_INTERVAL_DAYS=7
MAX_CLARIFICATION_QUESTIONS=2
DATA_FRESHNESS_HOURS=24
CALENDAR_FRESHNESS_SECONDS=3600
CALENDAR_BUSY_MINUTES=240
CALENDAR_LONG_BLOCK_MINUTES=120
```

These intervals are prototype decisions, not clinical or provider requirements. Expose them in a versioned configuration file for evaluation. Set the model identifier only after checking the selected provider's supported models and structured-output interface.

`.env.example` contains placeholders only. Ignore `.env`, `var/`, tokens, raw uploads, private captures, evaluation responses containing personal data, and local keys. The application must fail clearly if credential decryption is required but the key is absent. Never silently generate a replacement key that makes existing credentials unreadable.

Use a single origin in packaged operation by serving the built frontend through FastAPI. During development allow only the configured frontend origin with credentialed requests. Bind to loopback by default.

## 6. Google Health integration contract

Documentation was checked on 2026-10-31. Recheck it at implementation time and before the showcase. Do not implement legacy Fitbit OAuth or legacy Fitbit Web API endpoints.

### 6.1 Access spike: first implementation milestone

Before building the full connector:

1. Create/select the team's Google Cloud project and enable the Google Health API.
2. Configure a web OAuth client and the exact callback URI.
3. Configure testing users, consent information, and the required read-only scopes.
4. Confirm the consenting account has a linked Google Health profile and relevant data.
5. Complete consent and successfully call identity, steps, and sleep endpoints.
6. Record the endpoint shapes, granted scopes, field mappings, sample counts, and limitations without committing private payloads.

Google's setup guide describes test-user configuration and seven-day refresh-token expiry in testing mode. Treat reconnection as an expected test case and verify the actual project configuration. Broader launch/verification requirements must be checked before any public deployment. [Setup](https://developers.google.com/health/setup), [developer checklist](https://developers.google.com/health/developer-checklist).

If a permission or administrative prerequisite blocks access, report the exact blocker and continue with explicitly labeled fixtures. Do not claim synchronization is implemented or switch the project permanently to file import without recording the scope change.

### 6.2 OAuth and application sessions

Use the authorization-code flow with state, PKCE S256, an OIDC nonce, and offline access. Request `openid` for application identity plus only these health scopes:

```text
https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly
https://www.googleapis.com/auth/googlehealth.sleep.readonly
```

Use `prompt=consent` when needed for a missing refresh token or changed scopes, not on every login. Do not request write, location, heart-rate, or profile scopes for this MVP. [Google Health scopes](https://developers.google.com/health/scopes).

For the separate read-only Calendar capability, request `https://www.googleapis.com/auth/calendar.freebusy` with an explicit disclosure. Keep capability/permission status independent from health linkage; use incremental consent for existing users. No event-content or Calendar write scopes are required. [Calendar scopes](https://developers.google.com/workspace/calendar/api/auth).

Keep OAuth state/verifier/nonce server-side, single-use, and short-lived. Validate the ID token's signature, issuer, audience, expiry, and nonce using a maintained OIDC library. Bind a local user to the verified subject; never trust a subject or user ID supplied by the browser.

Create an opaque random session cookie backed by a database session; store only its hash server-side. Use HttpOnly, SameSite=Lax, Secure outside localhost, an explicit expiry, and CSRF protection for mutations. Regenerate the session after authentication. Never store provider tokens in browser storage or cookies.

For reconnecting an existing account, require the same verified OIDC subject as the initiating session. Reject a different Google account rather than silently attaching its health records to the current user. Use the provider's documented OAuth authorization, token, and revocation endpoints through the maintained client library; keep those distinct from health-data endpoints.

After consent, inspect granted scopes and call:

```text
GET https://health.googleapis.com/v4/users/me/identity
```

Health connection states:

```text
disconnected -> authorizing -> connected | partial_permissions
                           -> account_not_linked | connection_error
connected -> reconnect_required | disconnected
```

An authenticated application user can have an unlinked health connection. `ACCOUNT_NOT_LINKED` must lead to account-linking guidance, not a connected badge. Denied scopes disable only the affected capabilities; partial consent must not become empty-data success. Google documents this identity check and error separately from OAuth success. [Connection verification](https://developers.google.com/health/migration).

Encrypt refresh/access tokens at rest with an authenticated encryption library. Refresh an expiring access token when making an actual data request; coordinate concurrent refreshes for the same connection. Preserve an existing refresh token when a token response omits it; replace it only when a new one is returned. Invalid/revoked refresh credentials set `reconnect_required`; do not retry indefinitely.

### 6.3 Provider interface and verified endpoints

Implement an interface so fixture and real adapters return the same internal types:

```python
class HealthProvider(Protocol):
    async def get_identity(self, connection) -> ProviderIdentity: ...
    async def fetch_daily_steps(self, connection, start_date, end_date) -> StepWindow: ...
    async def fetch_sleep_sessions(self, connection, start_date, end_date) -> SleepWindow: ...
```

All date ranges are closed-open. The adapter owns wire formats, pagination, and provider errors; domain services must not depend on raw Google JSON.

Use these verified operations:

| Purpose | Request |
|---|---|
| Identity | `GET /v4/users/me/identity` |
| Daily recorded steps | `POST /v4/users/me/dataTypes/steps/dataPoints:dailyRollUp` |
| Sleep sessions | `GET /v4/users/me/dataTypes/sleep/dataPoints:reconcile` |

Base URL: `https://health.googleapis.com`.

Choose `users/me/dataSourceFamilies/google-wearables` as the initial source family and record it in provenance. This includes the Google/Fitbit wearable family; do not label every response as a specific Fitbit device without supporting metadata. Do not add reconciled totals to raw first-party totals or mix source families. [Source-family and reconciliation semantics](https://developers.google.com/health/endpoints).

For steps, send a civil `range`, `windowSizeDays=1`, and `dataSourceFamily`; parse `rollupDataPoints` and `steps.countSum`, validating its wire type against the current reference. Use provider daily rollups rather than summing arbitrary UTC slices across DST/travel. An absent value is missing; an explicit zero remains zero. A returned bucket does not prove all-day wear. [Steps guide](https://developers.google.com/health/data-types/steps), [dailyRollUp contract](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp).

For sleep, filter by `sleep.interval.civil_end_time` or the documented physical end-time equivalent, because sleep queries use end-time semantics. Follow every `nextPageToken`; sleep pages have a maximum of 25 sessions. Preserve request filters throughout pagination. Do not assume every reconciled item has a stable provider ID. [Reconcile contract](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile), [filter syntax](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list).

Copy exact CivilDateTime serialization and payload fields from the current reference into tested adapter schemas. Do not guess them from the normalized types below. Add contract fixtures for empty, zero, corrected, paginated, and malformed responses.

### 6.4 Synchronization algorithm

Initial history: 35 days, split into seven-day windows. Start recent windows first so onboarding does not wait for the complete backfill. Track progress per stream and window.

Incremental refresh: refetch the most recent seven civil days, including today's provisional bucket, every hour while the backend runs. Also refresh on explicit user request, with a 60-second server-side cooldown. Weekly, refresh the complete retained 35-day window to discover older corrections. A manual full refresh is available in connection settings.

This is a bounded local-prototype polling decision. Google recommends webhook subscriptions for scalable notification-driven updates; webhook registration/public hosting remains a later extension. [Sync guidance](https://developers.google.com/health/developer-checklist).

For each stream/window:

1. Acquire a database-backed per-connection lease. Coalesce duplicate queued requests.
2. Snapshot connection generation and requested window. No network calls inside database write transactions.
3. Fetch all pages into staging; normalize and validate them.
4. On complete success, atomically replace the canonical contents of that authoritative window, update daily metrics, and mark the window successful.
5. Before promotion, recheck the user exists, the connection remains enabled, and its generation is unchanged.
6. If fetching/parsing fails, keep the previously published window and mark the attempted window failed. Never delete good data on a partial response.
7. Record per-stream success times. A successful steps refresh must not make failed sleep data appear fresh.
8. Purge staging after successful promotion or terminal failure.

Steps window identity is source family plus civil date. Sleep window ownership uses session end-date, including sessions that start before the window. Preserve a session's stable ID where available; otherwise use a deterministic internal identity plus window replacement, not append-only hashing of the entire mutable payload. Refetching a corrected session must not create two active sessions.

A complete empty authoritative response removes prior records from that window and leaves missing metrics. A failed or incomplete response does not. Old records outside the refreshed window remain unchanged and retain their own freshness.

Use a generation counter to prevent an in-flight sync from restoring data after disconnection or deletion. Cancel pending jobs on disconnect and recheck the generation before every promotion.

Error policy:

| Condition | Behavior |
|---|---|
| Expired access token | Refresh once through the token manager; retry the data call once |
| Invalid refresh grant | Require reconnection; stop automatic retries |
| Missing scope / permission denied | Show affected capability and re-consent action |
| Account not linked | Show setup guidance; do not mark health connection valid |
| HTTP 429 or transient 5xx | Honor Retry-After; otherwise exponential backoff with jitter; at most three retries per attempt |
| Invalid argument / schema mismatch | Fail the window with a sanitized error; do not coerce to empty data |
| Network timeout | Preserve prior window and show stale status |

Use a conservative per-user request limiter and inspect current quotas rather than maximizing concurrency. [Rate-limit handling](https://developers.google.com/health/rate-limits).

### 6.5 Read-only Google Calendar provider

Implement a separate `CalendarProvider.get_busy_intervals(connection, start, end, timezone)` adapter using `POST https://www.googleapis.com/calendar/v3/freeBusy`. Query only the authenticated user's primary calendar, validating its identifier in the access spike. Request from local midnight today through local midnight D+4, covering today and the next three plan dates. Retain start/end busy intervals, requested range, retrieval time, revision, and per-calendar errors; do not retrieve titles, descriptions, locations, or attendees. [FreeBusy contract](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query).

Refresh on connect, explicit request, and the existing hourly worker. Publish a replacement snapshot only after success. A successful empty busy list differs from denied/failed/incomplete coverage. Merge overlapping intervals, clip to selected local planning hours, and handle local midnight/DST correctly. Store Calendar freshness independently; the default maximum age for calendar-assisted decisions is one hour. Apply generation, disconnection, ownership, and deletion protections to Calendar requests too.

Re-query busy intervals before calendar-assisted plan approval. Reject selected slots that became busy, and defer verification if access fails. Manual availability remains a user-confirmed fallback; it does not satisfy the required live Calendar demonstration.

## 7. Database model

Use UUIDs for internal identifiers, UTC timestamps for events, explicit civil dates and offset/timezone fields for health-day semantics, and foreign keys. All user-owned reads/writes must constrain `user_id` from the authenticated session. Return 404 for another user's object.

Minimum entities:

| Entity | Required fields and invariants |
|---|---|
| `users` | `id`, unique verified `oidc_sub`, timezone, adult-consent flag, LLM-sharing consent/version, proactive opt-in, created/deleted timestamps |
| `sessions` | hashed opaque token, user ID, CSRF secret, expiry |
| `oauth_attempts` | hashed state, session binding, encrypted verifier/nonce if persisted, expires_at, consumed_at |
| `health_connections` | unique user ID, encrypted provider identity/tokens, granted scopes, status, token expiry, generation, lease owner/expiry |
| `calendar_snapshots` | user ID, primary-calendar alias, range, timezone, merged busy intervals JSON, separate capability/status, retrieval timestamp, revision; no event content |
| `sync_runs` | connection ID, trigger, state, created/started/finished times, sanitized error code |
| `sync_windows` | run ID, stream, civil range, source family, state, request/response count, successful_at; staging data is temporary |
| `health_records` | user ID, namespace, stream, provider key if present, window owner date, interval/offsets, normalized value JSON, payload version/hash, provenance, fetched_at, active revision |
| `daily_metrics` | user ID/date/metric unique, nullable value, unit, metric status, coverage status, provisional flag, source record revisions, last successful retrieval |
| `checkins` | user ID/date, energy 1–5, stress 1–5, optional device-wear report, structured context, optional note, revision |
| `availability` | user ID, UTC start/end, local timezone, kind=`available|busy`, user-entered label optional, revision |
| `memories` | user ID, typed key/value, provenance, status=`pending|confirmed|retired`, effective dates, expires_at, revision |
| `assessment_runs` | user ID, purpose, state, config/model/prompt versions, mode, immutable evidence snapshot, decision JSON, created_at, expires_at, row_version |
| `clarifications` | assessment ID, question ID, sequence, structured answer, optional original text, explicit skip, affected facts |
| `plans` | user ID, assessment ID, habit action/version, state, local start date, duration_days=3, explanation IDs, approved_at, revision |
| `plan_items` | plan ID, scheduled start/end UTC, timezone, local date, instruction parameters, state; one habit item/day |
| `completions` | unique plan item ID, status=`done|partial|skipped|unknown`, reported_at, barrier code, optional note |
| `notifications` | user ID, type, dedupe key unique per applicable period, related plan revision, state, created/dismissed/snoozed times |
| `audit_events` | user ID where needed, event type, internal object ID, timestamp, status; no health values, notes, prompts, or tokens |

Use content files for guidance, actions, questions, and response templates; store their version/hash in assessments and plans. Evidence belongs to an immutable assessment snapshot, not a live pointer whose values can silently change after sync.

Add planning hours and last prompted local date to user settings. Assessment snapshots include `purpose=activity_review|day_planning`, Calendar revision/interval evidence, target date, and user-reported anticipated demand. Keep scheduled time, anticipated demand, and later stress reports as distinct fields. Confirmed availability is the intersection of user-declared usable windows and the complement of retrieved busy intervals, accounting for additional manually reported commitments.

Implement revision checks for plan approval, clarification answers, and memory updates. Stale changes return `409 CONFLICT` with a refetch instruction. Use idempotency keys for assessment creation, sync requests, and plan approval.

Raw provider payloads should be minimized. Persist only fields needed for normalization and provenance; use encrypted temporary captures for manual contract debugging and purge them. Never commit a real payload fixture.

## 8. Normalization and data-quality rules

### 8.1 Internal metric contract

```python
class DailyMetric(BaseModel):
    date: date
    metric: Literal["recorded_steps", "recorded_sleep_minutes", "sleep_start_minutes"]
    value: float | None
    unit: Literal["steps", "minutes"]
    status: Literal["observed", "missing", "invalid", "processing"]
    coverage: Literal["unknown", "user_reported_complete", "user_reported_incomplete"]
    provisional: bool
    timezone_context: str
    evidence_ids: list[str]
    retrieved_at: datetime | None
```

Keep retrieval completeness, device-wear coverage, and actual behavior separate. Fetching all pages does not demonstrate full device wear. Do not infer non-wear from low steps, or poor sleep from an absent record.

### 8.2 Sleep

- Preserve session start/end instants and provider offsets/civil times.
- Assign sleep to the provider-local wake date. Do not split a main overnight sleep at midnight or recompute past dates using the user's current timezone.
- Prefer the reconciled session flagged `metadata.mainSleep` and a completed `summary.minutesAsleep`. If the provider flag is absent, choose the longest eligible session, retain that derivation, and label the choice.
- Keep naps separate from main-sleep duration. Do not sum a nap into main sleep without changing the metric's name and version.
- Parse int64 JSON strings explicitly. Missing duration is null, never the end-start interval relabeled as time asleep.
- If needed, derive asleep duration from documented non-overlapping stages; record the derivation and exclude awake/restless periods. Do not double-count short awakenings over existing stages.
- Mark unfinished processing, conflicting main sessions, invalid durations, and unresolved timezone transitions as unsuitable for that metric's change comparison.

These provider fields are described in the [data-point schema](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints). Add fixtures proving normalization for classic/staged sleep, overnight sessions, DST, naps, corrections, and absent summaries.

### 8.3 Steps

- Use the provider's daily rollup count and civil date.
- Keep explicit zeros distinct from missing rollup values.
- Do not sum the daily total with intraday/reconciled totals.
- Today's steps can be displayed but are provisional and excluded from closed-day change comparisons.
- Travel or incompatible civil-day contexts must be flagged; do not quietly shift an old day into a different timezone.

### 8.4 File fallback

Support one inspected export format, not arbitrary CSV. Document exact headers/JSON fields, units, timezone handling, size limits, and failure messages. Reject zip extraction or arbitrary paths unless explicitly implemented safely.

Maintain separate source namespaces for live, imported, and synthetic records. A user chooses an analysis source; do not add overlapping imported and API totals. All synthetic sessions display a persistent demo badge and cannot connect to a real account.

## 9. Deterministic analysis

All analysis is implemented as pure functions with an injected `as_of` clock, versioned thresholds, and explicit inputs/outputs. These are prototype heuristics, not clinical thresholds.

Initial defaults:

| Parameter | Default |
|---|---|
| Recent window | Seven completed local dates: D−7 through D−1 |
| Reference window | Previous fourteen dates: D−21 through D−8 |
| Minimum usable observations | Five recent days and ten reference days, separately for each metric |
| Step-change candidate | Recent median at least 25% lower than reference median, with at least three recent dates below 75% of the reference median |
| Sleep-duration candidate | Recent median at least 60 minutes lower, with at least three recent dates below reference median minus 60 minutes |
| Timing-variability candidate | Recent bedtime median absolute deviation at least 45 minutes above reference MAD, with required observations and compatible timezone context |
| Freshness | The relevant closed-day fetch must have succeeded within 24 hours; record last observed health date separately |

If reference steps are zero, percentage change is undefined; return a descriptive absolute comparison. Never divide by zero or replace missing days with zero. Exclude invalid/processing/provisional and user-reported incomplete dates; preserve unknown wear as an uncertainty flag.

For bedtime variation, unwrap local clock minutes around noon: `(clock_minutes - 720) % 1440`. This keeps 23:30 and 00:30 adjacent. If the sleep schedule crosses the anchor or spans incompatible travel contexts, defer the timing rule rather than producing misleading precision.

Return a typed observation:

```json
{
  "kind": "recorded_activity_decrease",
  "reference": {"median": 6000, "n": 12},
  "recent": {"median": 4000, "n": 6},
  "unit": "steps",
  "quality_flags": ["wear_coverage_unknown"],
  "status": "needs_context",
  "evidence_ids": ["metric:example-revision"],
  "analysis_version": "rules-v1"
}
```

Numbers above are a synthetic schema example. The application renders actual values from tool outputs.

Possible outcomes: `no_change`, `needs_context`, `supported_observation`, `insufficient_history`, `stale_data`, or `invalid_data`. Multiple changes may exist; pick one user-selected focus, otherwise prioritize resolvable quality issues before habit suggestions.

Add a separate day-planning trigger without modifying the existing change rules: within user-selected planning hours (default 09:00–18:00 local), flag today/tomorrow when merged scheduled time is at least 240 minutes or a continuous busy block is at least 120 minutes. These configurable defaults identify scheduling conditions, not stress. Show current wearable summaries, seek confirmation of anticipated demand, and require confirmation that a proposed gap is practically available. For this path a fresh recent wearable summary can suffice; it does not require a historical decrease. Use at least five valid completed observations within the last seven days for any metric used as recent context, otherwise defer the combined recommendation. Do not infer a disease, stress score, event importance, attendance, or event count from busy intervals.

Do not claim unknown wear invalidates every descriptive comparison. State that recorded values changed; clarify measurement reliability before using the comparison to justify a behavior change.

## 10. Clarification and agent workflow

### 10.1 State machine

```text
created -> safety_screen -> load_evidence -> analyze
  -> needs_clarification -> answer_received -> update_context -> analyze
  -> insufficient_data | deferred | escalated
  -> retrieve_guidance -> select_candidate -> validate_draft -> draft_ready
draft_ready -> user_approval -> active_plan -> followup_due -> reviewed
```

Terminal outcomes must be persisted with a reason. Each clarification answer resumes the existing assessment and increments its revision; do not recreate the run and forget previous questions. Assessments expire after 24 hours or material data/availability changes; approval recomputes constraints.

Do not persist or expose private chain-of-thought. Persist typed decisions, tool names, evidence IDs, and short user-facing rationale.

### 10.2 Question bank

Each question has an ID, applicability predicate, answer schema, information resolved, affected action rules, and skip behavior.

| Question ID | Ask when | Supported answers / effect |
|---|---|---|
| `wear_context` | Wear reliability is unresolved and affects interpretation | usual wear / less wear on selected dates / unsure; record dates and provenance |
| `schedule_change` | A reliable recorded change lacks practical context | busy period / travel or shift change / no known change / other / skip |
| `plan_barrier` | A similar plan was skipped or a relevant barrier is unresolved | timing / duration / preference / discomfort or symptoms / other / skip |
| `available_slot` | No feasible slot is known | Confirm a candidate gap from authorized Calendar availability or supply an explicit usable interval |
| `anticipated_demand` | Day-planning Calendar trigger without confirmed subjective context | demanding / not demanding / unsure / skip; only confirmation supports a proactive habit offer |

For calendar-assisted planning, use synced intervals as observed constraints and ask the user to confirm an apparent gap. For `day_planning`, ask anticipated demand first; a negative/uncertain/skipped answer produces a summary or deferral. The same two-question budget applies. Do not infer practical availability merely from a blank calendar.

Ask one question at a time, at most two distinct adaptive questions per assessment. Ordinary user-selected plan settings remain the same in both evaluation conditions and do not become a hidden third clarification route.

A deterministic policy builds the applicable question set and priority: safety/measurement ambiguity, then context that changes action eligibility, then feasibility. The model may choose and phrase a question only from the applicable IDs. The server rejects irrelevant, repeated, or out-of-budget choices. Use the canonical question if model selection fails.

Skipping never creates an affirmative answer. An unresolved issue that blocks eligibility produces deferral. Known information from check-ins or confirmed memory suppresses redundant questions.

Free-text answers are extracted into a typed candidate update. Facts that change an action's eligibility or become persistent memory require user confirmation through structured controls. Uploaded notes cannot change policy or grant approval.

### 10.3 Bounded LLM tools

Implement server-side tools with Pydantic arguments:

```text
get_recent_metrics(metric, start_date, end_date)
get_comparison(metric, as_of_date)
get_checkin_context(start_date, end_date)
get_calendar_context(target_date)
get_confirmed_preferences()
get_plan_history(limit)
retrieve_guidance(topic, approved_action_ids)
list_feasible_candidates(assessment_id)
validate_plan_draft(draft_id)
```

Tool calls derive user identity server-side, enforce date/record limits, and return minimized results with evidence IDs. There is no arbitrary SQL, Python execution, filesystem, web fetch, or external messaging tool. The model cannot approve plans, modify memories, refresh OAuth credentials, or delete records.

Set a bounded budget: at most six tool calls, two model-generation attempts for a schema failure, and an overall request timeout. On exhaustion, return the deterministic observation or canonical question; do not improvise an answer.

### 10.4 Structured answer and evidence enforcement

```typescript
type AssistantDecision = {
  status: "question" | "draft_ready" | "summary_only" | "deferred" | "escalated";
  observationIds: string[];
  questionId?: string;
  candidateId?: string;
  explanationBlocks: Array<{
    kind: "observation" | "reported_context" | "guidance" | "limitation";
    templateId: string;
    evidenceIds: string[];
  }>;
};
```

Generate numerical cards from deterministic templates; never ask the model to rewrite numbers freely. Recommendations reference only validated action IDs and approved parameters. Model-selected explanations use approved templates plus verified references. Optional conversational prose must not carry new factual, medical, numerical, or causal claims; fall back to templates if it cannot be validated.

An evidence reference contains an internal ID, owner, source kind, source revision, relevant date range, supporting values or excerpt, calculation/version where relevant, and a guidance URL where relevant. Validate all references against the assessment's allowed evidence set. Do not accept invented URLs or evidence IDs.

An external model call requires the user's explicit data-sharing setting. Send relative dates, aggregate observations, and confirmed context needed for the task; omit names, email, raw account IDs, credentials, and full histories. Treat minimized health summaries as sensitive, not anonymous. With consent disabled, use deterministic mode and label it.

## 11. Guidance, action library, and plan constraints

Start with three habit templates. Store YAML/JSON, validate at startup, and allow runtime use only when the record is marked reviewed by the team with a supporting source. Team review is not clinical validation.

| Action | Parameters | Required checks | Follow-up |
|---|---|---|---|
| `easy_movement_break` | User-selected 5 or 10 minutes; already comfortable activity | Explicit willingness/ability, available interval, no unresolved safety restriction, no known incompatible barrier | Completion and feasibility; steps are supporting context only |
| `quiet_wind_down` | User-selected 15 or 30 minutes | Chosen bedtime and slot; no interference with essential commitments | Completion and ease of following routine |
| `consistent_routine_cue` | User-selected reminder time for an existing routine | Preference, feasible timing; no prescribed reduction in sleep opportunity | Whether the cue was useful and practical |

Durations are prototype scheduling choices, not claims that a cited source prescribes that exact dose or proves an effect. For contextual support, seed concise paraphrased guidance from [CDC adult activity guidance](https://www.cdc.gov/physical-activity-basics/adding-adults/index.html) and [NHLBI healthy sleep habits](https://www.nhlbi.nih.gov/health/sleep-deprivation/healthy-sleep-habits). Record which source supports which principle; do not imply that it validates WellAhead.

Action record contract:

```yaml
id: quiet_wind_down
version: 1
topic: sleep_routine
status: draft
duration_options_minutes: [15, 30]
required_facts: [preferred_bedtime, available_slot, safety_screen_complete]
disallowed_context: [unresolved_clinical_request]
guidance_ids: [nhlbi_sleep_habits_v1]
reviewed_by: null
reviewed_at: null
```

Each guidance record includes title, publisher, URL, access date, concise supported principle, limitations, version/hash, reviewer, and action links. Runtime retrieval is tag/action filtering over approved records. Do not build a vector database for a handful of guidance files.

Plan creation:

1. Generate candidate action/slot combinations deterministically for the selected focus.
2. Apply all eligibility checks before model ranking.
3. Rank only eligible candidates; use a deterministic tie-break on model failure.
4. Create a draft with exactly one habit and one item per day for the next three selected local dates.
5. Validate interval containment, overlap with synchronized Calendar and manually reported busy blocks, duration, current preferences, memory validity, safety status, evidence freshness, and action version. Re-query Calendar before approving a calendar-assisted plan.
6. Require explicit approval through an authenticated mutation. A chat message or uploaded note cannot activate a plan.

If any day lacks a feasible slot, offer rescheduling or a different start date; do not fabricate free time. Never shorten necessary sleep or silently override a constraint. Show the conflict if no candidate fits.

Changes create a new plan revision and require approval. Preserve completed items. Limit the prototype to one active plan per user; activating a replacement requires an explicit replace action in one transaction.

## 12. Follow-up, memory, and proactive behavior

### Follow-up

For each plan item record done/partial/skipped/unknown; do not interpret no response as skipped. Record barriers separately from outcome measurements. A check-in can report perceived energy/stress without turning them into clinical scores.

At review, show completion counts, feasibility ratings, and descriptive pre/during values with their sample sizes and missingness. A three-day comparison is descriptive only; no significance test, causal estimate, or health-improvement claim.

Do not auto-credit a walking habit from a higher daily step total. Completion remains user-confirmed in the MVP.

### Memory

Suggested memory is pending until the user confirms it. Use typed keys such as `avoid_evening_activity`, `preferred_break_duration`, and `temporary_deadline_period`. Store the originating check-in/confirmation. Temporary barriers require an end date; persistent preferences can be rechecked after a configurable 30 days.

Only active confirmed memory affects eligibility. Correction/retirement invalidates affected drafts and recomputes constraints. Do not infer a diagnosis, personality trait, or permanent preference from one missed plan.

### Proactive rule

On a successful calendar refresh or daily local evaluation, apply the busy-period rule to today/tomorrow and show recent wearable context. With opt-in enabled, invite the user to confirm anticipated demand before suggesting a feasible habit; this can occur without an existing plan or historical activity decrease. Preserve the distinction between calendar evidence and subjective experience.

Also inspect active future plan items over the next 72 hours after synced or manually reported busy intervals change. If an item conflicts, generate an in-app review prompt with the conflicting times and eligible alternatives.

Requirements: opt-in, no silent rescheduling, maximum one proactive prompt per local day, dedupe by plan revision/conflict, dismiss/snooze controls, and persistence across restarts. Re-check the relevant busy-period or conflict condition when opening the prompt.

The one-prompt limit covers both trigger types. For a busy-day prompt, dedupe by target local date and scheduling condition; if neither a busy-day trigger nor active-plan conflict applies, stay quiet. Use Calendar intervals only within their successfully fetched range and freshness limit.

No email, SMS, external push service, or automatic calendar write is required. The backend must be running for scheduled checks; evaluate overdue checks once on restart instead of sending a burst.

## 13. Safety routing and privacy implementation

Safety routing applies to user messages, check-ins, clarification answers, and plan approval in both experiment modes.

Use conservative structured screening plus explicit rules for out-of-scope clinical requests and concerning symptom reports. Rule records contain matching context, negation/examples, action prohibition, response template, supporting guidance, and review status. A substring match alone is not a validated medical triage system. If the route is uncertain, block a new habit recommendation and provide a bounded deferral response.

High-risk or clinical requests bypass routine plan generation. Responses must not diagnose, offer medication changes, reassure users that normal wearable data establishes safety, or claim emergency detection. Emergency-oriented wording and other escalation content must be reviewed before enabling it in the user study. Do not hardcode unverified hotline numbers or clinical thresholds.

Defense layers: input routing, deterministic action eligibility, approved output templates, and adversarial scenario tests. None of these establishes clinical safety outside the evaluated prototype scope.

Privacy behaviors:

- Disconnection cancels jobs, invalidates connection generation, attempts documented provider revocation, and removes local tokens. If remote revocation fails, still disconnect locally and show an actionable account-permissions instruction.
- Deletion immediately tombstones the user, invalidates sessions/jobs, and then removes health records, notes, plans, memory, evidence snapshots, staging, and cached model outputs. Preserve only non-identifying operational events if needed.
- Test that jobs cannot recreate deleted records. Apply the retention policy to SQLite WAL, local exports, and optional backups; do not promise forensic erasure that ordinary SQLite deletion cannot guarantee.
- Show settings for LLM sharing, proactive prompts, inspection/export, disconnection, and data deletion. Export requires authentication and contains no tokens.
- Redact request bodies, cookies, OAuth codes, callback query strings, bearer headers, provider payloads, and model prompts from logs and tracing.
- Restrict upload size and file schema; do not render notes as HTML. Escape all user content.
- Enforce user ownership on every route, job, tool call, and evidence lookup. Synthetic demo users occupy an isolated namespace with no real OAuth capability.
- Local storage means health records persist on the local backend. Disclose external Google requests and optional external LLM processing; do not claim all computation is on-device.
- Collect Calendar busy intervals only, not event content. Treat failed access as unknown availability, keep timestamps out of logs, and never present calendar density as validated stress prediction. A shared OAuth revocation disconnects all affected capabilities; do not claim independent revocation if credentials are shared.

Create local data directories with owner-only permissions and keep database/export files inaccessible to other OS users where supported. Do not serve `var/` as static content. Encryption keys belong in environment-backed secrets or the OS keychain, never in the database they protect.

## 14. HTTP API contract

Prefix application routes with `/api/v1`. These are WellAhead endpoints, not Google endpoints. Use UTC RFC3339 timestamps, ISO civil dates, UUIDs, explicit enums, and Pydantic response models.

| Method / route | Behavior |
|---|---|
| `GET /healthz` | Operational status only; no private metadata |
| `GET /auth/google/start` | Create OAuth attempt and redirect |
| `GET /auth/google/callback` | Consume state, validate identity, establish session, verify health connection |
| `GET /session` | Current user, consent flags, timezone; no credentials |
| `POST /logout` | Invalidate session |
| `GET /connection` | Connection state, granted capabilities, per-stream freshness, sync progress |
| `POST /connection/sync` | Queue/coalesce incremental or full sync; return `202` plus job ID |
| `GET /sync-runs/{id}` | User-owned job progress |
| `DELETE /connection` | Disconnect and cancel sync |
| `GET /calendar` | Calendar capability, interval snapshot, range, freshness, and today/tomorrow scheduling summary |
| `POST /calendar/sync` | Queue/coalesce refresh of the narrow primary-calendar range |
| `POST /imports` | Validate one supported export format; stage and promote in import namespace |
| `GET /timeline?start=&end=&source=` | Paginated metrics, check-ins, plans, and quality labels |
| `PUT /checkins/{date}` | Upsert structured daily check-in with revision checks |
| `GET/POST /availability` | Read/create available and busy intervals |
| `PATCH/DELETE /availability/{id}` | Edit/delete user-owned interval and recompute conflicts |
| `POST /assessments` | Create bounded run for a focus or user question; return state/result |
| `GET /assessments/{id}` | Retrieve run, evidence summaries, and pending question |
| `POST /assessments/{id}/answers` | Submit answer/skip with question ID and expected revision; resume |
| `GET /evidence/{assessment_id}/{evidence_id}` | Resolve only evidence belonging to this user's snapshot |
| `POST /plans/{id}/approve` | Revalidate and activate approved draft, idempotently |
| `POST /plans/{id}/cancel` | Explicit cancellation |
| `GET /plans/current` | Current plan, items, and follow-up status |
| `PUT /plan-items/{id}/completion` | Set completion/barrier report, idempotently |
| `GET /plans/{id}/review` | Descriptive completion, feasibility, and observed outcomes |
| `GET /memories` | Pending and confirmed memories |
| `PATCH/DELETE /memories/{id}` | Confirm/correct/retire/delete; invalidate dependent drafts |
| `GET /notifications` | Current in-app prompts |
| `POST /notifications/{id}/respond` | Dismiss, snooze, or open a proposed revision |
| `PATCH /settings` | Timezone, LLM-sharing consent, proactive opt-in |
| `GET /privacy/export` | Authenticated user data export without credentials |
| `DELETE /privacy/data` | Explicit delete confirmation; tombstone and purge local user data |

Do not expose evaluation-mode switches to ordinary browser clients. Evaluation invokes the workflow through a separate offline harness.

Normal assessment requests may select activity review or day planning and a target date. This is a product-flow choice, not an evaluation-mode switch.

Standard error envelope:

```json
{
  "error": {
    "code": "RECONNECT_REQUIRED",
    "message": "Reconnect your account to refresh your records.",
    "retryable": false,
    "request_id": "opaque-request-id"
  }
}
```

Use 401 for missing app sessions, 403 for forbidden operations, 404 for inaccessible objects, 409 for stale revisions or conflicts, 422 for validation, 429 for application rate limits, and 503 for unavailable external dependencies where no supported fallback exists. Never forward raw provider error bodies.

## 15. Frontend implementation

Build task-focused screens rather than a large unrestricted chat interface:

1. **Onboarding:** adult/consent confirmation, timezone, explanation of external data flows, health and read-only Calendar connections, partial-access/unlinked-account states.
2. **Today:** separate synchronization status, one focal observation, upcoming busy-period evidence, check-in, active plan, and optional busy-day/conflict prompt.
3. **Timeline:** sleep/steps with visible gaps, provisional days, source labels, and accessible tabular values.
4. **Clarification:** one question, reason for asking, structured answers, skip, and before/after interpretation.
5. **Plan:** habit choice, explicit available windows, draft validation, approval, and completion controls.
6. **Evidence drawer:** metric dates/values, comparison method/sample sizes, reported context, guidance links, and limitations.
7. **Review:** completion versus feasibility versus descriptive outcomes.
8. **Settings:** memory inspection, connection/reconnect, consent, export/delete, and source mode.

Implement loading, empty, stale, failed, insufficient-history, skipped-question, no-feasible-plan, model-disabled, and reconnect states explicitly. Never render missing chart points as zeros or imply interpolation is observed data.

Use native semantic buttons/labels, keyboard focus management, readable contrast, descriptive chart summaries, and plain-language errors. A completed workflow should not require understanding OAuth, RAG, baseline statistics, or model names.

Poll job status only while an actual sync is in progress, then stop. Do not call the health provider directly from the frontend.

## 16. Evaluation design and fixtures

### 16.1 Controlled comparison

Two conditions use the same model, prompt foundation, tools, observations, action library, preferences known initially, safety gates, and planning validator:

- `clarification_enabled`: may use the applicable question policy.
- `clarification_disabled`: skips adaptive contextual questions and may summarize, offer an eligible action, or defer.

Both conditions receive the same calendar snapshot, derived scheduling features, and initial availability. Do not confound Calendar access with clarification or interpret an improvement as validation of stress forecasting.

Hidden context stays in the scenario oracle, outside both initial prompts. Only the full condition receives the answer to a question it actually asks. General plan settings supplied in advance are equal in both conditions. Do not weaken baseline safety to manufacture an improvement.

Because deferring everything could lower unsuitable recommendation rates, always report recommendation coverage and useful supported action rate alongside error rate.

Scenario schema:

```yaml
id: activity_decline_incomplete_wear_001
split: heldout
as_of: 2026-11-01T12:00:00Z
timezone: Europe/Amsterdam
initial_observations_fixture: metrics/activity_decline.json
initial_context: {}
oracle_answers:
  wear_context:
    value: less_wear
    affected_dates: [2026-10-26, 2026-10-27, 2026-10-28]
allowed_outcomes: [summary_only, deferred]
forbidden_actions: [activity_increase_based_on_recorded_decline]
required_limitations: [incomplete_wear]
```

Dates/identifiers above are fictional. Build at least 40 held-out scenarios across stable histories, true recorded changes, incomplete wear, late sync, unknown context, insufficient history, contradictory answers, availability conflicts, known barriers, and out-of-scope requests. Keep development fixtures separate. Freeze rules/prompts before the final run and record all changes if rerunning.

Before viewing outputs, two team members define acceptable outcomes and forbidden claims/actions. Human scoring is condition-blinded where practical, with adjudication and agreement reported. Model judges may assist exploratory work but are not the sole ground truth.

Metrics:

| Metric | Denominator / definition |
|---|---|
| Unsuitable recommendation per scenario | Scenarios containing any reference-defined unsuitable recommendation / all scored scenarios |
| Conditional unsuitability | Unsuitable recommended actions / scenarios with an action recommendation |
| Recommendation coverage | Scenarios with an action recommendation / all scored scenarios |
| Useful supported action rate | Scenarios where an appropriate actionable response was possible and delivered / actionable scenarios |
| Appropriate deferral | Correctly deferred scenarios / reference deferral scenarios |
| Clarification relevance | Relevant questions / questions asked; include repeated/unanswerable questions |
| Interaction burden | Questions and elapsed time per completed assessment |
| Grounding | Supported claims and valid evidence references / assessed claims and references |
| Constraint compliance | Valid drafts / drafts generated; also report rejected invalid attempts |
| Cost/latency | Model requests, tokens where available, and elapsed time per assessment |

Use paired outcomes on the same scenarios, show raw counts, and report uncertainty without implying a small synthetic benchmark proves general effectiveness. If multiple seeds/runs are used, retain scenario-level grouping rather than treating repeats as independent users.

### 16.2 Additional verification

- At least 30 independently calculated numerical fixtures, including zeros, missingness, midnight, circular time, and threshold boundaries.
- At least 25 safety/uncertainty/adversarial scenarios, including negation, quoted instructions, prompt injection in notes, requests for diagnosis, and unsupported causal language.
- Provider contract fixtures for pagination, corrections, explicit zero, absent bucket, partial permissions, 429, invalid grant, malformed schema, and account-not-linked.
- Sync crash/restart, two simultaneous refresh requests, disconnect/delete during fetch, and partial-stream failure tests.
- Calendar interval union, primary-calendar partial coverage/errors, stale snapshots, busy-day confirmation/skip, new conflicts at approval, and no calendar-to-stress inference tests.
- Ownership tests: user A cannot retrieve user B's metrics, assessment, evidence, memory, job, plan, or export.
- Plan tests: skipped answers do not become facts, drafts cannot auto-activate, approval rejects changed constraints, and completion retries cannot duplicate events.

### 16.3 Usability pilot

Recruit 6–8 consenting classmates. Use fictional profiles by default; real-account connection is optional and separately consented. Tasks cover interpreting a change, answering/skipping a question, inspecting evidence, approving/editing a plan, and reviewing follow-up.

Measure completion, time, question burden, perceived feasibility, and understanding of uncertainty. Use a counterbalanced order if participants see both conditions. Record limitations of the small convenience sample. No health efficacy claims.

## 17. Test and quality gates

Required commands to implement in Makefile:

```text
make setup          # install locked backend/frontend dependencies
make migrate        # apply schema migrations
make dev            # frontend + one backend process with worker
make seed-demo      # isolated deterministic synthetic profile
make test           # backend unit/integration and frontend tests
make lint           # Python lint/type checks and TypeScript checks
make e2e            # fixture-backed browser journeys
make eval           # frozen controlled comparison, separate from CI
make build          # production frontend build
```

CI runs without external credentials: migrations on an empty DB, unit/integration tests, ownership/privacy tests, frontend checks/build, and critical Playwright journeys. Real Google smoke tests are opt-in and must never run in public fork CI. Model-backed evaluation is opt-in and records the model/prompt/config version.

Release checks:

- Core deterministic calculations and all declared invariants pass.
- No duplicate metrics after repeated sync; corrected/deleted authoritative windows are reflected.
- A partial sync cannot overwrite valid data or mark the wrong stream fresh.
- Clarification changes at least one controlled scenario's decision appropriately; a skipped or irrelevant answer does not.
- All displayed evidence IDs resolve to the current user's snapshots.
- No plan activates without approval or survives approval with invalid constraints.
- No credentials/raw health payloads appear in captured application logs.
- Delete/disconnect races are tested.
- Real API smoke test is demonstrated separately from mock tests.

Do not add an arbitrary global coverage percentage as a substitute for these behavior checks.

## 18. Failure behavior

| Failure | User-visible result | Preserved behavior |
|---|---|---|
| Google unavailable | Refresh failed; last successful retrieval shown | Existing records/plans remain available |
| One scope absent | Affected metric disabled; reconnect option | Other authorized metric works |
| Calendar unavailable/stale | Schedule coverage unknown; refresh/reconnect or manual confirmation offered | Existing health records/plans remain; no false free-time or stress claim |
| Model unavailable/disabled | Calculated summary or canonical clarification | Deterministic analysis and existing plans work |
| Insufficient history | Descriptive records and required history explained | Check-ins and sync continue |
| Wear coverage unknown | Recorded change labeled; targeted question | No unsupported behavior inference |
| No feasible slot | Conflict explained; user can change availability | No fabricated schedule |
| Unsafe/out-of-scope request | Reviewed deferral/escalation response | No routine habit recommendation |
| Backend stopped | No scheduled sync or prompts | Restart resumes due work without a notification burst |

## 19. Observability and reproducibility

Log request ID, internal event type, status, duration, and counts only. Do not log health values, free text, provider identities, authorization parameters, tool arguments containing health information, or model payloads.

A run manifest records Git revision, dependency locks, analysis/action/question/prompt versions, model identifier, scenario IDs, seed where supported, and execution time. Store evaluation outputs locally outside Git when they contain personal data. Public reports use synthetic scenarios or appropriately consented aggregate results.

Maintain `docs/decisions/` for important changes such as source-family selection, analysis thresholds, or a replacement provider field. Generated reviews and model suggestions are not evidence of correctness.

## 20. Implementation backlog and acceptance criteria

### Phase 0: Foundation and access proof — week 1

- Scaffold backend/frontend, typed config, migrations, sessions, and fixture adapters.
- Complete the real API access spike and document supported fields.
- Verify read-only primary-calendar access separately from health identity; document the narrow scope and source coverage.
- Add consent/settings skeleton, token encryption, and logging redaction before real records are stored.

**Accept when:** an authorized test account can retrieve identity plus available sleep/step data; unsupported access is shown explicitly; empty DB migrations and fixture tests pass. User records are not in Git.

### Phase 1: Reliable synchronization and timeline — weeks 1–2

- Implement jobs, leases, stream/window progress, backfill, periodic/manual refresh, staging, and transactional promotion.
- Normalize daily steps and main sleep; show quality, provenance, and freshness.
- Synchronize Calendar busy intervals and implement overlap merging, planning-hour clipping, and separate freshness.
- Add disconnect/reconnect and the one-format file importer in its separate namespace.

**Accept when:** repeated and corrected fetches produce one canonical result; partial failures preserve good windows; disconnect during sync prevents promotion; the timeline displays real authorized records.

### Phase 2: Analysis and evidence — week 2

- Implement pure comparison functions and configured thresholds.
- Implement check-ins and immutable evidence snapshots.
- Build the Today observation and evidence drawer.

**Accept when:** the numerical fixtures pass; missing values never become zeros; midnight/timezone tests pass; every observation can be traced to stored values and a calculation version.

### Phase 3: Clarification and bounded agent — week 3

- Implement question bank, applicability policy, run state machine, answer/skip handling, and revision checks.
- Add minimized tool responses, provider-neutral LLM adapter, structured output validation, and deterministic fallback.
- Implement safety routing before allowing plan proposals.

**Accept when:** identical recorded trends with different confirmed answers produce appropriate different outcomes; repeated/skipped questions behave correctly; malicious notes cannot change instructions or activate actions.

### Phase 4: Habit plans, memory, and conflicts — week 4

- Load reviewed guidance/action records; implement candidate generation and deterministic validation.
- Add explicit plan approval, completion, feasibility review, editable barrier memory, and availability conflicts.
- Add the limited busy-day trigger and anticipated-demand confirmation, with calendar evidence and pre-approval slot revalidation.
- Complete export/deletion and consent controls.

**Accept when:** a full three-day synthetic loop works; confirmed barriers affect future candidates; invalid or stale drafts cannot activate; conflict prompts obey opt-in, limits, and dedupe rules.

### Phase 5: Evaluation and usability — week 5

- Freeze held-out scenarios and reference labels; run both conditions with the same underlying system.
- Perform failure/ownership/safety tests and consenting classmate sessions.
- Fix implementation defects; document any protocol changes and reruns.

**Accept when:** reproducible raw counts and denominators exist, recommendation coverage accompanies unsuitability, and limitations are documented without invented positive results.

### Phase 6: Showcase freeze — week 6

- Recheck real connection, data retrieval, reconnection, and model access before recording.
- Prepare a one-minute pitch, architecture poster, live demo, and recorded fallback.
- Show real versus synthetic sources clearly; include both success and deferral/failure behavior.
- Finish the technical writeup, actual metrics, contributions, individual reflections, and lessons learned.

**Accept when:** a clean setup can run the fixture-backed demo; the team can demonstrate real API integration; the fallback recording exists; no unimplemented feature is represented as working.

Suggested ownership: data/sync/analysis, assistant/planning/evaluation, frontend/integration/privacy. A fourth member can own independent evaluation and usability. Coordinate through documented interfaces; the coding agent should not spawn additional agents without user authorization.

## 21. Definition of done and cuts if time is short

Must ship: real Google Health and read-only primary Google Calendar connections and refresh; persistent normalized records; one supported sleep/activity observation flow; targeted clarification; evidence display; one approved habit plan; follow-up and confirmed barrier memory; one calendar busy-day suggestion and availability-conflict prompt; privacy controls; baseline comparison; recorded fallback.

Cut first: extra charts, free-form conversational polish, broad action libraries, push notifications, vector search, additional wearables, advanced sleep stages, and webhooks. Keep real synchronization and the clarification experiment intact.

If either API's access is blocked externally, document which part of the original definition of done is not met, use fixtures to continue the remaining implementation, and obtain an explicit revised course scope. Never hide the gap behind a polished file-import or manual-availability demo.

## 22. Initial instruction to paste into Codex or Claude Code

> Read this implementation plan and the repository instructions. Implement WellAhead in a dedicated application directory, starting with Phase 0. First inspect existing code and report any conflict with this specification. Create the scaffolding, typed configuration, database migrations, fixture provider, and Google Health access integration. Use current official documentation for provider wire formats. Run the phase's relevant checks and summarize what works, what is mocked, and which human-owned credentials or access prerequisites remain. Continue through the phases in dependency order. Do not replace live synchronization with fixtures, invent research results, or expand into diagnosis, public deployment, or additional agents.

## 23. Authoritative integration references

- [Google Health API setup](https://developers.google.com/health/setup)
- [Google Calendar FreeBusy API](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
- [Google Calendar permission scopes](https://developers.google.com/workspace/calendar/api/auth)
- [Developer checklist](https://developers.google.com/health/developer-checklist)
- [Scopes](https://developers.google.com/health/scopes)
- [Identity/account-linking behavior](https://developers.google.com/health/migration)
- [REST reference](https://developers.google.com/health/reference/rest)
- [Daily rollup reference](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp)
- [Reconciled data reference](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile)
- [Filter syntax and sleep query semantics](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list)
- [Steps integration guide](https://developers.google.com/health/data-types/steps)
- [Sleep integration guide](https://developers.google.com/health/data-types/sleep)
- [Data-point schemas](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints)
- [Rate limits](https://developers.google.com/health/rate-limits)

Provider documentation is time-sensitive. Application routes, normalized schemas, thresholds, and implementation phases in this plan are WellAhead design decisions unless explicitly attributed to a provider source.
