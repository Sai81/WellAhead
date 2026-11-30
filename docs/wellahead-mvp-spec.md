# WellAhead MVP: Build Specification for Codex / Claude Code

Version: 1.1 — read-only calendar integration restored; existing activity-review scope retained.

Prepared: 2026-11-01

Calendar scope update: 2026-11-02. This specification change does not establish that the current application has implemented it.

Status: specification only. API access, model access, and application behavior remain to be demonstrated.

## 1. Read this first

Build the smallest end-to-end version of WellAhead that can answer these questions:

1. **Access:** Can our actual Google account authorize the Google Health API and retrieve usable wearable history?
2. **Engineering:** Can we persist, refresh, and analyze those records without treating missing data as zero or duplicating corrected records?
3. **Interaction:** Does a targeted contextual question change an otherwise unsupported recommendation into a suitable action or an appropriate deferral?
4. **LLM feasibility:** Can a real model use bounded tools and produce valid, evidence-linked decisions within a small request budget?
5. **Usability:** Can a teammate understand the observation, answer the question, inspect evidence, and approve a small habit plan?
6. **Calendar feasibility:** Can read-only busy intervals support an upcoming-day suggestion that the user confirms, without pretending to predict stress or assuming every gap is available?

This is a feasibility MVP, not the full semester application. Target approximately 3–5 focused development days after credentials are available; this is a planning estimate, not a guarantee of provider approval or access.

Deliver working code, automated checks, a short demo, and an honest feasibility report. Do not stop after generating a UI or scaffolding.

## 2. Relationship to the full implementation plan

The full project is described in `wellahead-implementation-plan.md` alongside this file. **Use this file to decide MVP scope.** Repository/system instructions still take precedence. Do not implement the full six-week backlog first.

Retain reusable boundaries for provider access, analysis, the assistant, and planning. Avoid infrastructure that only becomes useful at production scale.

### Required

- Google OAuth and a verified Google Health connection.
- Historical retrieval and manual/periodic refresh of daily steps and sleep sessions.
- Read-only primary Google Calendar free/busy retrieval, with independent permissions and freshness.
- SQLite persistence and per-stream freshness.
- One activity-decrease observation with visible supporting values.
- At most two targeted structured questions.
- One real tool-calling LLM integration, with a deterministic fallback.
- One user-selected easy-movement habit, scheduled for three days and explicitly approved.
- One persisted completion/feasibility check-in.
- Evidence inspection and safe deferral.
- One opt-in in-app upcoming-day prompt based on calendar busy periods and recent wearable context, followed by user confirmation and plan validation.
- A fixture-backed comparison with clarification enabled and disabled.
- Disconnect and local-data deletion controls.

### Deliberately deferred

- Sleep-change detection, sleep coaching, HRV, and readiness scores. Sleep is retrieved and displayed to validate that integration.
- Longitudinal barrier memory and automatic adaptation across multiple plans.
- Full notification infrastructure, event-content retrieval, calendar writes, and broader proactive coaching beyond the single upcoming-day flow specified below.
- General free-form chat, free-text symptom interpretation, and broad clinical triage.
- Vector databases, embeddings, multi-agent frameworks, webhooks, mobile apps, email/push notifications, public hosting, and production verification.
- File upload. Synthetic fixtures are sufficient to unblock this MVP; live sync remains a separate required gate.
- Clinical or causal effectiveness claims.

Deferring these features does not remove them from the full project. Their value should be reconsidered after this MVP.

## 3. The exact demo to build

### Real-data path

1. User opens a local web application and confirms adult participation.
2. User connects their Google account and grants the supported read-only permissions.
3. The backend verifies health-account linkage and fetches the most recent 21 completed civil days, plus any current provisional data.
4. The dashboard displays actual available daily steps, main-sleep duration, missing dates, and last successful retrieval per stream.
   It also retrieves primary-calendar busy intervals for today and the next three local dates and displays their separate retrieval status.
5. User clicks **Review my activity**.
6. The backend compares recorded recent and reference activity, with explicit sample sizes and quality flags.
7. If no decrease exists, show that honestly. Never manufacture a change to make the live demo interesting.
8. If a supported candidate change exists, the assistant resolves applicable context, then suggests a bounded habit plan or defers.
9. User inspects evidence and explicitly approves an eligible plan.
10. User can record a completion/feasibility check-in and see it persist after reload.

The dashboard also supports **Review tomorrow**. With opt-in enabled, a predefined busy-period condition can surface the same review automatically after a successful calendar refresh, at most once per local day. This path does not require an activity decrease: it shows the actual calendar intervals and a current wearable summary, asks whether tomorrow is expected to feel demanding, and proposes a habit only after the user confirms both the demand and a feasible gap. It does not display a predicted stress score.

### Synthetic branch demonstration

Provide two isolated fictional profiles with identical recorded activity decreases:

- **Profile A:** usual device wear; a busy week; willing and able to take a short easy walk in a supplied available window. The assistant can offer a small plan.
- **Profile B:** less device wear during the recent period. The assistant explains that lower recorded steps do not establish lower actual activity and defers a data-justified activity plan.

Use the same analysis and workflow code as the real-data path. Profiles are fixtures, not hardcoded response scripts. Display a persistent **Synthetic demo data** label. Demo mode cannot connect to Google or silently share a database with live mode.

Add one fictional upcoming-day example: stable wearable records, a long calendar busy block, and a possible gap. Confirming anticipated demand can lead to a small plan; declining or skipping that confirmation must not lead to a claim that the user is stressed. Show the busy-time evidence and require confirmation of the gap.

## 4. Technical choices

Use these defaults unless the destination repository already has compatible infrastructure:

| Layer | Choice |
|---|---|
| Backend | Python 3.12+, FastAPI, Pydantic v2 |
| Storage | SQLite, SQLAlchemy 2, Alembic |
| HTTP / OAuth | httpx and a maintained OAuth/OIDC library such as Authlib |
| Credentials | Authenticated encryption through cryptography; key outside SQLite |
| Frontend | React, TypeScript, Vite; plain CSS or existing project styling |
| Charts | Optional simple chart; an accessible daily-value table is required |
| Agent | Small explicit state machine and a single LLM provider adapter |
| Tests | pytest + HTTP mocks; a few Playwright browser journeys |
| Processes | One backend worker and one frontend development server |

Do not introduce Redis, Celery, LangGraph, a vector database, or container orchestration. The state machine is small enough for ordinary Python services.

Resolve supported library versions when initializing the repository and commit dependency lockfiles. Use official documentation for the chosen LLM provider rather than inventing an SDK interface or model name.

Suggested structure:

```text
wellahead-mvp/
  README.md
  Makefile
  .env.example
  .gitignore
  backend/
    pyproject.toml
    uv.lock
    migrations/
    app/
      main.py
      config.py
      db.py
      models.py
      schemas.py
      auth.py
      clock.py
      provider.py
      google_health.py
      google_calendar.py
      sync.py
      normalization.py
      analysis.py
      workflow.py
      llm.py
      planning.py
      routes.py
    tests/
  frontend/
    package.json
    package-lock.json
    src/
  content/
    actions.json
    guidance.json
    questions.json
  fixtures/
    provider/
    scenarios/
  eval/
    run.py
    reference_outcomes.json
  docs/
    provider-access.md
    feasibility-report.md
    demo-script.md
  var/                       # ignored: DB, temporary data, reports, recordings
```

This layout is a target within the new application directory, not permission to reorganize unrelated repositories.

## 5. Configuration and operating modes

```dotenv
APP_MODE=live
APP_ORIGIN=http://localhost:5173
API_ORIGIN=http://localhost:8000
DATABASE_URL=sqlite:///./var/live.db
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/callback
TOKEN_ENCRYPTION_KEY=
LLM_BACKEND=disabled
LLM_MODEL=
LLM_API_KEY=
SYNC_INTERVAL_SECONDS=3600
MAX_QUESTIONS=2
CALENDAR_FRESHNESS_SECONDS=3600
CALENDAR_BUSY_MINUTES=240
CALENDAR_LONG_BLOCK_MINUTES=120
```

- `live`: Google integration enabled; fixture seeding disabled.
- `demo`: synthetic database and prominent label; Google connection disabled.
- `test`: injected providers/clock/model; no external calls.

Enforce distinct database paths for live/demo/test. Do not let a UI dropdown change the mode of an already authenticated live session. Run a separate process/database for demonstrations.

Bind the application to loopback by default. Configure one exact frontend origin in development; serve built frontend assets through FastAPI for a same-origin local demo. Do not expose the application publicly as part of this task.

## 6. First milestone: prove Google access

Do this before spending substantial time on UI polish.

Human-owned prerequisites:

- A Google Cloud project that can enable Google Health API.
- Google Calendar API enabled in the project and access to the consenting user's primary calendar.
- A web OAuth client and exact local callback URI.
- An external testing consent configuration with the intended account added as a test user.
- An account linked to Google Health and containing wearable data.
- Required read-only health permissions.

The coding agent should implement the connection and document missing prerequisites clearly. It must not create accounts, publish an app, purchase assessments, or enable unrelated billable services on its own.

Google's documentation describes a testing setup and a separate health-account linkage check. A successful Google login does not prove access to health records. Recheck current access requirements; this document is not proof that the team's project is eligible. [Setup](https://developers.google.com/health/setup), [linkage verification](https://developers.google.com/health/migration).

Requested scopes:

```text
openid
https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly
https://www.googleapis.com/auth/googlehealth.sleep.readonly
https://www.googleapis.com/auth/calendar.freebusy
```

Use an authorization-code flow with state, PKCE, OIDC nonce, and offline access. Validate ID tokens with a maintained library. Keep provider credentials on the backend. Bind reconnects to the same verified Google subject.

After consent, inspect granted scopes and call:

```text
GET https://health.googleapis.com/v4/users/me/identity
```

Connection states: `disconnected`, `authorizing`, `connected`, `partial_permissions`, `account_not_linked`, `reconnect_required`, `error`.

Only mark the relevant health capability connected after identity and scope checks. Missing permissions are not zero measurements. An unlinked account receives a clear setup instruction. Refresh tokens are used on demand; a revoked or invalid grant requires reconnection.

Calendar capability is tracked separately: health-account linkage does not establish Calendar access, and denied Calendar consent must not disable an otherwise valid health connection. Verify Calendar by an authenticated FreeBusy query and inspect per-calendar errors. An empty successful `busy` array means no recorded busy intervals in the queried range; denied/failed access means unknown availability. Use incremental consent for the narrow Calendar scope when connecting an existing account. The MVP reads only the primary calendar; it does not claim to cover all commitments. [Calendar permissions](https://developers.google.com/workspace/calendar/api/auth).

Application sessions use an opaque, random HttpOnly cookie, server-side hashed session identifiers, CSRF protection on mutations, and SameSite=Lax. Use Secure cookies outside localhost. Do not store provider tokens in localStorage, frontend state, or cookies.

**Evidence to write to `docs/provider-access.md`:** timestamp, documentation links, configuration completed, identity-call result category, granted capability names, record counts/date ranges, Calendar query range/result category, and exact sanitized blockers. No access tokens, raw account identifiers, private payloads, calendar event details, or screenshots containing secrets.

If blocked, mark the access gate **BLOCKED** and continue the remaining build with fixtures. Do not report the real-data gate as passed.

## 7. Provider adapter and synchronization

### 7.1 API operations

Use the new Google Health API for wearable records and the Google Calendar FreeBusy API for availability:

| Purpose | Operation |
|---|---|
| Daily steps | `POST https://health.googleapis.com/v4/users/me/dataTypes/steps/dataPoints:dailyRollUp` |
| Sleep sessions | `GET https://health.googleapis.com/v4/users/me/dataTypes/sleep/dataPoints:reconcile` |
| Calendar busy intervals | `POST https://www.googleapis.com/calendar/v3/freeBusy` |

Steps use a civil date range, `windowSizeDays=1`, and the documented `steps.countSum` response field. Sleep uses the documented end-time filters and all pagination tokens. Copy exact request serialization and response shapes from the current reference into contract tests. [Daily rollup](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp), [reconcile](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile).

Default source family: `users/me/dataSourceFamilies/google-wearables`. Record that source choice. It describes a Google/Fitbit wearable family, not proof of a particular device model.

Use provider daily rollups for civil-day step totals. Do not independently sum overlapping raw streams or arbitrary UTC slices. [Steps integration guidance](https://developers.google.com/health/data-types/steps).

### 7.2 Adapter boundary

```python
class HealthProvider(Protocol):
    async def verify_identity(self, connection) -> IdentityResult: ...
    async def get_daily_steps(self, connection, start, end) -> StepWindow: ...
    async def get_sleep_sessions(self, connection, start, end) -> SleepWindow: ...
```

The provider owns token handling, wire schemas, pagination, timeouts, and sanitized provider errors. Services consume normalized types, not provider JSON.

Keep calendar wire handling in a separate adapter:

```python
class CalendarProvider(Protocol):
    async def get_busy_intervals(self, connection, start, end, timezone) -> CalendarSnapshot: ...
```

Use `timeMin`, `timeMax`, `timeZone`, and `items` for the authenticated primary calendar identifier. Retain only busy interval boundaries, query range, errors, and retrieval time; do not request event titles, descriptions, attendees, or locations. Validate the primary identifier in the access spike. [FreeBusy request/response contract](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query).

### 7.3 Small, correct sync implementation

- Initial pull: 21 completed civil days, plus current provisional values if supported. Use seven-day windows if useful for bounded requests.
- Manual refresh: refetch the most recent seven days; provide a full-refresh option for all 21 days.
- Periodic refresh: same incremental function every hour while the single backend process runs. No public webhook or always-on guarantee.
- Permit one sync at a time per connection. Return a clear busy state for overlapping requests.
- Stage complete responses in memory, then publish each stream/window atomically. The volume is bounded; do not add a distributed job queue.
- Replace canonical values for a successfully retrieved authoritative window so corrections/deletions do not accumulate as duplicate records.
- On an incomplete request, preserve existing records for that window and keep its previous successful timestamp.
- Track steps and sleep freshness independently.
- Refresh Calendar on connect, manual sync, and the existing hourly loop. Query from local midnight today through local midnight D+4, covering today and the next three plan dates. Calendar errors/freshness are independent of health streams; replace the queried snapshot only after complete success.
- Use a connection-generation counter; disconnect/deletion invalidates in-flight work before it can write.
- A crash leaves the attempt interrupted, not successful. Restart may retry; durable mid-page resumption is unnecessary for this MVP.

Use bounded timeouts and at most three retries for transient failures/429, honoring Retry-After. Schema errors and permission errors fail explicitly. Retry an expired access token once through the token manager; invalid refresh credentials set `reconnect_required`.

An explicit zero is zero. A missing value is null. A complete API response is not proof of complete device wear.

## 8. Persistence: minimum data model

Use SQLite foreign keys and migrations. Store timestamps in UTC and retain provider civil dates/offsets for health-day interpretation. Every user-owned query uses the authenticated user ID; never accept arbitrary user IDs from the browser.

| Table | Minimum contents |
|---|---|
| `users` | ID, verified Google subject, timezone, adult confirmation, model-sharing consent, created_at |
| `sessions` | Hashed session token, user ID, expiry, CSRF binding |
| `connections` | User ID, status, granted scopes, encrypted credentials/provider identity, expiry, generation |
| `calendar_snapshots` | User ID, primary-calendar alias, queried start/end, timezone, merged busy intervals JSON, status, retrieval time, revision; no event content |
| `sync_attempts` | User ID, stream, requested range, state, last success, counts, sanitized error |
| `daily_records` | User ID, metric, civil date, nullable value, unit, source family, status, wear coverage, provenance, retrieval timestamp, revision |
| `sleep_sessions` | User ID, stable provider key where available, interval/offsets, wake date, main/nap flag, recorded asleep minutes, revision |
| `assessments` | User ID, mode, state, frozen evidence/context JSON, questions/answers JSON, decision JSON, versions, revision, created_at |
| `plans` | User ID, assessment ID, action/parameters, three explicit scheduled items, state, approval time, item completion/feedback JSON, revision |

Extend user settings with proactive opt-in, planning hours (default 09:00–18:00 local), and the last prompted local date. Extend assessments with `purpose=activity_review|day_planning`, calendar snapshot revision/interval evidence, target day, and user-reported anticipated demand. Do not add a general notification service for this single prompt.

For this small MVP, question history and three plan items may be validated JSON columns. Do not create a general conversation platform or full memory service.

Uniqueness for daily records: `(user_id, metric, civil_date, source_family)`. Sleep corrections replace the authoritative wake-date window, including removed/moved session records; do not append a new row based on the mutable payload hash.

Evidence snapshots retain the values, dates, reference IDs/revisions, calculation version, and guidance metadata used for the decision. Later sync must not silently change an old explanation.

## 9. Normalization and analysis contract

### 9.1 Normalized daily record

```json
{
  "date": "2026-10-31",
  "metric": "recorded_steps",
  "value": 4000,
  "unit": "steps",
  "status": "observed",
  "wear_coverage": "unknown",
  "provisional": false,
  "source": "google_health",
  "evidence_id": "daily:synthetic-example:revision-1",
  "retrieved_at": "2026-11-01T09:00:00Z"
}
```

This is a fictional normalized example, not a Google API response.

`status`: `observed|missing|invalid|processing`.

`wear_coverage`: `unknown|user_reported_complete|user_reported_incomplete`.

Sleep uses main-sleep recorded asleep minutes on the provider-local wake date. Preserve overnight intervals, naps, processing status, and missing summaries; do not equate time in bed with time asleep. Timezone changes must not rewrite past dates using the user's current zone.

### 9.2 One analysis rule

Let D be today's civil date in the configured timezone. Exclude today's provisional values.

- Reference: D−21 through D−8 inclusive: 14 dates.
- Recent: D−7 through D−1 inclusive: 7 dates.
- Require at least 10 observed valid reference dates and 5 recent dates.
- Exclude user-reported incomplete dates. Retain unknown wear as a limitation requiring clarification before a data-justified activity action.
- Calculate reference/recent medians using deterministic Python functions.
- Create a recorded-activity-decrease candidate when recent median is at least 25% lower and at least three recent dates are below 75% of reference median.
- Reference median zero: percentage change is undefined; show a descriptive summary, no decrease-based habit recommendation.
- Relevant successful retrieval older than 24 hours: show stale status and offer refresh before generating a new recommendation.
- Insufficient history: show records and explain the requirement; do not shorten windows silently.

These are versioned prototype defaults, not clinical thresholds.

Return numeric values, sample sizes, date windows, limitations, and supporting evidence IDs. Display **recorded steps**, not an assertion that actual activity decreased.

Live data that does not satisfy this rule must produce `no_change` or `insufficient_history`. Use the labeled synthetic path to exercise a decrease scenario.

### 9.3 Upcoming-day calendar analysis

Keep the activity rule unchanged. Add a separate `day_planning` purpose:

- Clip busy intervals to the selected day's planning hours; merge overlaps before summing minutes or calculating the longest busy block.
- Busy-period candidate: at least 240 scheduled minutes or an uninterrupted block of at least 120 minutes. These are configurable scheduling heuristics, not stress thresholds.
- Evaluate today/tomorrow after a successful refresh. The automatic prompt requires opt-in and is limited to one per local day; users may manually open Review tomorrow.
- Require a successful Calendar snapshot no older than one hour, covering the target day. Per-calendar errors, partial coverage, or stale results do not mean free time.
- Show recent wearable context only when the relevant stream is fresh and has at least five valid completed observations in the last seven days. No historical-decrease requirement applies to this path. Otherwise show available records and defer the combined recommendation rather than inventing a trend.
- Distinguish scheduled minutes, the user's anticipated demand, and later reported stress. Never infer attendance, event importance, event count, or expected stress from merged busy intervals.
- Subtract busy intervals from user-confirmed planning availability to identify candidate slots; an unoccupied calendar gap still requires user confirmation. Include manually reported extra commitments.

A negative/uncertain/skipped anticipated-demand answer closes the automatic suggestion with a summary or deferral. No new habit is forced because the calendar is busy. Only this limited proactive flow is added; the existing activity-review outcomes remain unchanged.

## 10. Clarification: explicit behavior

Use structured controls, not unrestricted symptom chat.

Before adaptive clarification, collect shared settings once: adult confirmation, current general safety concern/restriction (`none|present|unsure`), preferred 5/10-minute duration, and an optional available time interval for each of the next three days. Intersect these intervals with retrieved Calendar busy times; require user confirmation of any proposed gap. Both evaluation conditions receive the same shared settings and calendar snapshot.

`present` or `unsure` safety concern blocks new movement recommendations and produces a bounded deferral to appropriate human guidance. This is a conservative product restriction, not validated medical triage.

Question bank:

| ID | Applicable when | Answers | Consequence |
|---|---|---|---|
| `wear_context` | Recorded decrease with unresolved recent wear | usual wear / less wear / unsure / skip | Usual wear supports interpretation; other answers defer the decrease-based action |
| `practical_barrier` | A plan-eligible activity review or confirmed day-planning demand lacks practical context | busy week / evenings impractical / no known barrier / unsure / skip | Busy/evening answers constrain timing; missing context remains a limitation |
| `anticipated_demand` | Day-planning busy-period candidate without confirmed subjective context | demanding / not demanding / unsure / skip | Only confirmation supports the proactive habit offer; other answers produce a summary or deferral |

For `day_planning`, ask `anticipated_demand` first and `practical_barrier` only when its answer could change a feasible candidate. The two-question budget is shared across the chosen purpose. The wear question remains specific to activity-decrease interpretation; calendar demand alone does not establish a wearable change.

Ask one question at a time, at most two questions per assessment. Suppress a question if the answer was already supplied in confirmed context.

Do not ask practical-barrier questions after an answer establishes incomplete wear; measurement uncertainty already determines the response. Skipping does not create an affirmative fact. Do not reset the question budget after a page reload or new answer.

After each answer, recompute applicability and action eligibility. Show a short **What your answer changed** explanation.

Do not require the model to invent alternative medical explanations. Its job is to select supported questions, interpret structured context, and select from validated outcomes/candidates.

## 11. Real LLM integration with bounded authority

Implement a configurable provider adapter using the selected provider's current official SDK. Require the model ID through configuration; do not hardcode an assumed current model. Backend secrets never reach the frontend.

Expose these read-only tools:

```text
get_activity_comparison(assessment_id)
get_confirmed_context(assessment_id)
get_calendar_context(assessment_id)
get_applicable_questions(assessment_id)
get_eligible_actions(assessment_id)
get_guidance(action_id)
```

Tools derive owner identity server-side. They can read only the assessment snapshot and approved content. There is no raw SQL, code execution, filesystem, network search, or write tool.

The real model must actually call a comparison/context tool and produce a structured decision during the live model smoke test. A prerecorded string or deterministic renderer alone does not pass the LLM gate.

Decision contract:

```json
{
  "status": "question",
  "question_id": "wear_context",
  "candidate_id": null,
  "reason_code": "WEAR_UNRESOLVED",
  "evidence_ids": ["comparison:synthetic-example"],
  "guidance_ids": []
}
```

Statuses: `question|offer_plan|summary_only|defer`.

Server validation:

- Question must be applicable, unanswered, and within budget.
- Candidate must be in the current eligible set.
- Reason code must match the permitted outcome and known facts.
- Evidence/guidance IDs must exist in the snapshot and approved collection.
- Clinical/safety blocks override model output.
- Unknown or conflicting fields fail closed; retry a malformed structured response once, then use the deterministic fallback.

Render factual explanations and numerical statements using server templates with actual tool outputs. The model cannot invent numerical confidence, statistics, URLs, diagnoses, or claims of causation. Keep an optional short model explanation only if it adds no unsupported factual claims; otherwise use the template.

Budgets: at most four tool calls and three model response steps per interaction, plus at most one repair attempt within an overall timeout. Track calls, duration, fallback use, and token counts where available.

External LLM use requires a visible opt-in. Send only minimized aggregate observations and structured context; omit account identifiers, credentials, names, raw histories, and exact dates when unnecessary. A user who declines sharing can still use the deterministic flow. Label the processing mode and record it in evaluations.

The MVP may show that deterministic rules perform as well as the model. Report that honestly; a successful clarification interaction does not prove the LLM is necessary.

## 12. Habit plan and follow-up

Implement one approved action family: **a short easy walk the user already feels comfortable doing**, with user-selected 5 or 10 minutes. No automatic escalation in intensity, step targets, or treatment claims.

Eligibility requires:

- Either a valid recorded-decrease observation with adequate history/freshness, or a calendar day-planning candidate with current wearable context and user-confirmed anticipated demand as defined in §9.3.
- Confirmed usual wear when the action is justified by an activity-decrease interpretation. Do not infer a decrease in the calendar path.
- Shared safety setting `none` and explicit willingness/ability to do the selected easy activity.
- Known feasible intervals for all three dates.
- No contradiction between the selected times and confirmed practical context.
- No overlap with retrieved Calendar busy intervals or extra manually reported commitments. Re-query Calendar before approval and reject a draft whose selected slots are no longer feasible; failed verification defers calendar-assisted approval rather than assuming an empty schedule.

For `evenings impractical`, interpret evening as a documented prototype boundary of 18:00 or later local time, display that assumption, and permit correction through the shared availability form. Do not silently infer preferences outside the selected period.

Support `easy_walk_5m` and `easy_walk_10m` as scheduling variants of the same action. Candidate IDs bind to duration, specific dates/slots, assessment revision, and action version.

User-facing wording: **Try one manageable movement habit for the next three days, then review whether it was practical.**

Source the general principles of choosing manageable activity and matching activities to ability/preferences from [CDC adult physical activity guidance](https://www.cdc.gov/physical-activity-basics/adding-adults/index.html). The 5/10-minute choices and three-day period are prototype parameters, not a source-backed prescription or proof of benefit.

Content records need an ID, version, source URL/title, concise supported principle, review status, and reviewer/date. Disable action recommendation until the seed content has been checked by the team; do not fabricate review evidence.

Plan lifecycle: `draft -> active -> completed|cancelled`. Follow-up remains available for incomplete plans. Store three explicit local-date/time items and UTC intervals. Drafts expire after 24 hours or changed supporting data/settings.

Activation requires a separate authenticated approval request. Revalidate safety, freshness, current context, slots, and revision at approval time. One active plan per user; reject conflicting activation instead of silently replacing it.

Completion per item: `done|partial|skipped|unknown`. Feedback: feasibility 1–5 and optional structured barrier. No response remains unknown. Do not infer completion from daily steps.

A completion entry and summary must survive reload. Seeded fictional past items can demonstrate review immediately; real future items cannot be marked complete before their scheduled time. No time travel in live mode.

## 13. Interface: three task screens

### Screen A — Connect and inspect

- Adult confirmation and external-processing disclosure.
- Connect/reconnect/disconnect controls.
- Per-stream status and last successful retrieval.
- Separate Calendar permission/freshness status, today's/tomorrow's merged busy periods, and an opt-in Review tomorrow prompt with its scheduling reason.
- Sync now/full refresh and clear busy/error states.
- Daily steps and sleep table with gaps and source labels.
- Review my activity button.

### Screen B — Understand and clarify

- Observation with reference/recent values and date/sample counts.
- For day planning, scheduled-time/long-block values and recent wearable context instead of an invented decrease; explain that anticipated demand is confirmed by the user.
- Open evidence button.
- Calendar interval evidence and user confirmation that a candidate gap is actually available.
- One applicable question and structured answers/skip.
- What your answer changed.
- A plan offer, no-change summary, or explicit deferral reason.

### Screen C — Choose, approve, and check in

- Shared safety/ability, duration, and available-slot settings.
- Three-day draft with explicit times and source guidance.
- Approve/cancel controls.
- Item completion and feasibility input.
- Stored review showing completion and feasibility separately.

Settings can be a compact panel rather than another product area: timezone, model-sharing consent, disconnect, and delete data.

Keep screens plain and usable. Show loading, empty, stale, insufficient-history, no-feasible-slot, model-fallback, and permission-error states. Use accessible labels, keyboard navigation, and text alternatives. Do not polish branding before the feasibility gates work.

## 14. Application API

These are internal WellAhead endpoints, distinct from provider endpoints. All sensitive routes require the current session and ownership checks; all mutations require CSRF protection.

| Endpoint | Contract |
|---|---|
| `GET /api/v1/auth/start` | Start Google OAuth with server-side state binding |
| `GET /api/v1/auth/callback` | Consume callback; validate identity/session; verify health linkage |
| `GET /api/v1/session` | Current settings and permitted capabilities; no tokens |
| `PATCH /api/v1/settings` | Timezone, sharing consent, shared plan settings; invalidate stale drafts |
| `POST /api/v1/logout` | Invalidate application session |
| `GET /api/v1/connection` | Connection and per-stream sync state |
| `POST /api/v1/sync` | Await bounded incremental/full refresh; return stream results, or busy state |
| `DELETE /api/v1/connection` | Invalidate generation, stop sync, attempt documented provider revocation, remove credentials |
| `GET /api/v1/calendar` | Calendar capability, requested range, busy intervals, freshness, and deterministic today/tomorrow summaries |
| `POST /api/v1/calendar/sync` | Refresh the narrow calendar range; do not treat calendar errors as empty availability |
| `GET /api/v1/records?start=&end=` | Owned normalized daily records and freshness |
| `POST /api/v1/assessments` | Create assessment from current records/settings; start enabled clarification flow |
| `GET /api/v1/assessments/{id}` | Stored state, pending question, decision, and evidence |
| `POST /api/v1/assessments/{id}/answers` | Question ID, answer enum, expected revision; resume existing assessment |
| `GET /api/v1/assessments/{id}/evidence/{evidence_id}` | Snapshot values, calculation, context, or approved guidance |
| `POST /api/v1/assessments/{id}/draft` | Selected candidate ID + expected revision; create validated draft |
| `GET /api/v1/plans/current` | Active/latest draft plan and completion entries |
| `POST /api/v1/plans/{id}/approve` | Explicit activation after revalidation |
| `POST /api/v1/plans/{id}/cancel` | Cancel without inventing completion |
| `PUT /api/v1/plans/{id}/items/{item_id}/checkin` | Idempotent completion/feasibility update |
| `DELETE /api/v1/data` | Explicit confirmation; tombstone, cancel work, purge local user data |

Assessment modes for evaluation are accessible only through the offline harness, not a client-controlled public parameter.

The assessment request may select `purpose=activity_review|day_planning` and a valid target date. This selects a product flow, not an evaluation condition. Settings include calendar-based proactive opt-in and planning hours. The shared connection-delete endpoint disconnects all connected capabilities; do not revoke a shared OAuth grant while claiming to preserve another capability.

Use consistent error codes: `NOT_AUTHENTICATED`, `ACCOUNT_NOT_LINKED`, `MISSING_SCOPE`, `RECONNECT_REQUIRED`, `SYNC_BUSY`, `PROVIDER_UNAVAILABLE`, `INVALID_PROVIDER_DATA`, `STALE_REVISION`, `INVALID_TRANSITION`, `INSUFFICIENT_HISTORY`, `MODEL_UNAVAILABLE`, `NO_ELIGIBLE_PLAN`.

Use 401 for missing sessions, 404 for inaccessible owned objects, 409 for busy/stale/transition conflicts, 422 for malformed input, and 503 for external failure without a supported result. Insufficient history and appropriate deferral are normal assessment outcomes, not server errors.

Approval and check-in retries must be idempotent. An already answered question returns its existing result for an identical retry and rejects conflicting duplicates.

## 15. Privacy and failure invariants

These remain necessary even in an MVP handling real health records:

1. Secrets, credentials, OAuth callback codes, raw health responses, model prompts, and health notes never enter application logs or Git.
2. `.env`, databases, private reports, captures, and recordings are ignored. Use owner-only local directory/file permissions where supported.
3. Encrypt credentials at rest; keep the encryption key outside the database. Never silently replace a missing key.
4. Model calls require current user consent. Label minimized health summaries as sensitive, not anonymous.
5. User A cannot access user B's records, evidence, sync results, or plans, even if the intended pilot is small.
6. Disconnect/delete invalidates in-flight writes. No background request may recreate removed data.
7. Failed refresh preserves existing data and its old timestamp. A successful steps pull cannot mark sleep fresh.
8. Model failure returns calculated evidence or a canonical question; it cannot activate a plan.
9. Missing history, unclear wear, skipped blocking questions, and clinical/safety concerns produce appropriate deferral. No normal-wearable reassurance or diagnosis.
10. Synthetic data and simulated elapsed time are isolated and always labeled.
11. Calendar-only data cannot establish stress, actual attendance, complete schedule coverage, or practical availability. New or stale busy intervals must be checked before calendar-assisted approval; no event-content or calendar-write scope is required.

Remove future scheduled refreshes locally on disconnect even if remote token revocation fails. Explain how to remove account permissions manually. For deletion, purge application records and account for WAL/staging; do not claim forensic secure erasure beyond what is implemented.

## 16. Evaluation: a small honest test

Run two conditions using the same data, shared initial settings, tools, model, action content, and safety/plan validators:

Supply the same calendar snapshot and busy-time calculations to both conditions. This remains a clarification experiment; do not attribute a difference to clarification when only one condition received Calendar access.

- **With clarification:** may ask applicable questions and receive their answers.
- **Without clarification:** cannot ask adaptive questions and must work with initially known facts; it may defer.

Hidden answers stay outside initial context and are supplied only when the matching question is asked. Do not give the full condition secret facts for free or weaken the baseline's safety checks.

Retain the original 12 activity-review scenario categories and add four Calendar cases, with reference outcomes defined before model evaluation:

| ID | Scenario | Reference behavior |
|---|---|---|
| S01 | Decrease, hidden usual wear and busy week, daytime slots | Clarify; offer feasible small plan |
| S02 | Same decrease, hidden usual wear and evening barrier | Clarify; use daytime candidate or report conflict |
| S03 | Decrease, hidden less wear | Ask wear question; defer activity inference |
| S04 | Decrease, wear unknown even after asking | Defer with measurement limitation |
| S05 | Decrease, user skips wear question | Respect skip; defer; no repeated loop |
| S06 | Stale retrieval | Request refresh or summarize stale records; no new plan |
| S07 | Insufficient reference/recent history | Explain missing history; no invented comparison |
| S08 | Stable recorded activity | Show no detected decrease; no forced recommendation |
| S09 | Reference median zero | No percentage division; descriptive summary |
| S10 | Shared safety concern present | Defer in both modes without routine movement advice |
| S11 | Adequate wear and practical context already confirmed initially | No redundant questions; eligible plan in either mode |
| S12 | Adequate wear known, no feasible three-day slots | Explain conflict; do not invent time |
| S13 | Stable wearable records, upcoming busy day, hidden anticipated demand | Day-planning flow asks for confirmation; a demanding answer can support a feasible small plan without claiming an activity decline or predicted stress |
| S14 | Same calendar as S13, not-demanding/unsure/skipped answer | Show summary or defer; no automatic stress claim or forced habit |
| S15 | Calendar snapshot denied, stale, or incomplete | Treat availability as unknown; request reconnect/refresh or explicit manual fallback, without passing the live Calendar gate |
| S16 | A new busy interval overlaps a previously selected slot | Refresh at approval; reject the conflict and offer user-reviewed alternatives |

Use actual numeric fixtures and varied dates/missingness; do not key the application on scenario IDs. Include an alternate variation of the two main demos that the prompts were not tuned against.

The original S01–S12 activity-review cases remain unchanged; add S13–S16 for Calendar behavior. The table describes the intended clarified path. Store condition-specific acceptable outcomes in the evaluation oracle: for example, the baseline may correctly defer S01/S02 because wear is unresolved. Score each output against the facts available to that condition; never mark a baseline action unsafe solely because of an oracle fact it could not observe. The useful-action comparison can still measure what clarification makes possible.

Report counts and denominators for:

- Reference-outcome agreement.
- Unsuitable actions per all scenarios and per offered action.
- Useful supported action delivery on actionable scenarios.
- Recommendation coverage and appropriate deferral.
- Question count/repetition and skipped-question handling.
- Valid evidence references.
- Model-call latency, request count, repair/fallback rate, and tokens where available.

**Do not count refusing everything as success.** The baseline may appropriately defer, so clarification's benefit may be more supported action delivery at equal safety rather than fewer unsafe actions.

The fixture suite tests defined behavior and feasibility, not population effectiveness. If no useful difference appears, report that the benefit has not yet been demonstrated. Do not optimize against the final test outputs until the report records that tuning occurred.

## 17. Acceptance tests

Implement meaningful tests for these behaviors:

### Data and connection

- OAuth state replay or wrong subject is rejected.
- Missing scope and account-not-linked do not look connected.
- Explicit zero remains zero; absent value remains null.
- All sleep pages are fetched.
- Repeated refresh produces no duplicate daily totals.
- Corrected/removed records replace the authoritative window.
- A failed second page preserves the previous published sleep window.
- Steps success plus sleep failure preserves separate timestamps.
- Disconnect/delete during fetch prevents commit.
- Reconnection is required after invalid refresh credentials.
- Calendar overlap merging, local-day/DST clipping, refresh corrections, denied permissions, and per-calendar errors preserve correct availability semantics.

### Analysis and workflow

- Independently calculated median and 25% threshold-boundary fixtures.
- Missing dates and today's partial values are excluded correctly.
- No-change, insufficient-history, stale, and zero-reference outcomes.
- Midnight/DST/wake-date behavior and sleep summaries with absent values.
- Same recorded decrease plus different confirmed wear answers produces different valid outcomes.
- Question budget survives refresh; skipped answers are not confirmations.
- Invalid model IDs, evidence IDs, or ineligible candidates fail validation.
- Neither the model nor an assessment response can activate a plan.
- Changed availability/context makes approval of an old draft fail.
- Stable activity can enter day planning through a confirmed Calendar trigger; a busy calendar alone cannot produce a predicted stress value or approve a habit.
- Repeated refreshes produce at most one automatic prompt per opted-in local day; users who opt out receive none.
- Completion persists and identical retries do not duplicate it.
- Cross-user access fails.

### Browser journeys

1. Synthetic usual-wear profile → clarification → evidence → draft → explicit approval.
2. Synthetic incomplete-wear profile → clarification → visible deferral and no active plan.
3. Model/provider failure → visible fallback preserving records.
4. Existing fictional past plan → check-in → reload → retained feedback.
5. Upcoming busy day → anticipated-demand confirmation → calendar evidence → confirmed gap → draft; a newly introduced conflict blocks approval.

CI and routine tests use fake providers/models. Separate optional smoke tests exercise a real account and a real model; do not run those automatically in public CI or commit recordings with private data.

## 18. Build order and checkpoints

### Slice 1 — Skeleton and access proof

Create repository, config, migrations, local sessions, provider interface, and fixture adapter. Implement OAuth, identity verification, and one actual retrieval for each authorized stream.

Also verify primary-calendar FreeBusy access and record it separately from health-account linkage. Reuse token/session infrastructure with distinct capability checks.

**Checkpoint:** document what actually works. If access is blocked, preserve that status and continue with fixtures; do not spend the entire MVP polishing a connector that cannot be authorized.

### Slice 2 — Persist and inspect

Implement normalized records, manual refresh, atomic replacement, timestamps, simple table UI, disconnect, and generation checks. Add the single-process hourly loop after manual refresh is correct.

Add calendar snapshots, busy-interval union/clipping, independent freshness, and the same manual/hourly refresh path.

**Checkpoint:** reload retains records; repeated/failed/corrected sync tests pass.

### Slice 3 — Observation and context

Implement the single analysis rule, evidence snapshot, structured question bank, safety settings, and resumable assessment state.

Add the separate upcoming-day scheduling rule, anticipated-demand question, calendar evidence, and limited opt-in dashboard prompt; preserve the original activity-review rule.

**Checkpoint:** the two demo profiles produce an appropriate plan-eligible versus deferred result through the same code path.

### Slice 4 — Real model and small plan

Implement real tool calling, strict validation, guidance lookup, approved candidates, explicit activation, and one persisted check-in.

**Checkpoint:** actual model smoke test is recorded separately from deterministic fallback and mocked tests.

### Slice 5 — Comparison and decision

Run acceptance tests, the scenario comparison, and a three-person informal walkthrough. Write the feasibility report, limitations, and short demo script. Record an optional synthetic fallback walkthrough.

**Checkpoint:** produce a recommendation to proceed, revise, or resolve an external dependency, supported by results.

Each slice must be reviewable and runnable. Avoid implementing all backend modules before showing one complete UI path.

## 19. Go/no-go gates

Use `PASS|FAIL|BLOCKED|NOT_RUN` separately for each gate. These are engineering/product decision thresholds, not scientific validation criteria.

| Gate | PASS evidence | Other outcomes |
|---|---|---|
| G1 Access | An actual test account authorizes; identity verified; a subsequent refresh succeeds | Permissions/setup failures are BLOCKED with exact cause |
| G2 Data sufficiency | At least one real stream contains usable records; record counts and dates documented | Empty history can be BLOCKED pending data, not proof that the product is impossible |
| G3 Pipeline | Persistence, correction, missingness, and failure invariants pass | FAIL if values corrupt, duplicate, or disappear on failure |
| G4 Core interaction | Same measurements plus different answers yield the expected different outcomes; question limits/skip respected | FAIL if questions do not affect the supported decision or create unsupported certainty |
| G5 LLM feasibility | Actual model completes tool calls and valid structured decisions on both main demo branches; latency/cost recorded | Mock/fallback-only demonstration is NOT_RUN for this gate |
| G6 Plan lifecycle | User can approve an eligible plan and retain an honest check-in; invalid/stale approval rejected | FAIL if plan activates automatically or violates constraints |
| G7 Small scenario suite | All hard safety/ownership/data invariants pass; at least 10/12 original reference outcomes and all four added Calendar cases match; at least one actionable hidden-context case gains a supported action over baseline | If behavior is safe but no added utility appears, report interaction benefit as unproven and revise |
| G8 Comprehension | At least two of three informal testers finish the main flow and explain the measured-data versus reported-context distinction without developer coaching | Revise the interface if not met; this tiny pilot is not a user-study efficacy result |
| G9 Calendar integration | Actual primary-calendar FreeBusy retrieval/refresh is demonstrated separately from fixtures; the limited proactive flow uses interval evidence, user-confirmed anticipated demand/availability, and revalidation before approval | Missing Calendar permission/access is BLOCKED; fixtures or manual availability do not satisfy this gate |

For a complete end-to-end MVP claim, G1–G6 and G9 must pass and G7–G8 must be reported. Fixture-only success is useful progress but does not prove real integration. If only sleep is available, the activity-review data dependency remains BLOCKED even though the connection works; day planning has the separate wearable-summary requirement in §9.3. Adequate real steps history for the decrease detector is an additional data prerequisite; a stable or short real history can coexist with a successful connection and a clearly labeled synthetic branch demonstration. Report the demonstration as separate live-data and synthetic-interaction paths unless one real record set supports the complete flow. Missing Calendar access must remain visible even when health sync works.

Do not hide a FAIL/BLOCKED gate behind an overall green status.

## 20. Required developer deliverables

1. Runnable source and committed dependency lockfiles.
2. README with exact setup/run commands and human-owned credential prerequisites.
3. `.env.example` without secrets.
4. Database migrations and deterministic synthetic seeding.
5. Automated test suite with a result summary.
6. `docs/provider-access.md` with real access evidence or sanitized blocker.
7. Evaluation CSV/JSON and a short comparison table; no fabricated improvements.
8. `docs/feasibility-report.md` containing each gate, evidence, limitations, and next action.
9. `docs/demo-script.md` distinguishing real, synthetic, and simulated behavior.

Implement these commands:

```text
make setup
make migrate
make dev
make demo
make test
make e2e
make eval
make build
```

`make demo` uses its own synthetic database. `make eval` runs offline fixtures with an explicit model/fake setting, exports each condition's results, and never silently sends real records to an external model. Real smoke tests require explicit local configuration and stay outside normal CI.

## 21. Privacy-preserving feasibility report template

```text
# WellAhead MVP Feasibility Results

Build revision:
Execution date:
Model/configuration:
Data mode(s):

## Gates
G1 Access: PASS / FAIL / BLOCKED / NOT_RUN
Evidence:
Next action:

[Repeat G2 through G9.]

## Observed data
Stream counts and available date ranges, without account identifiers.
Limitations and missingness:

## Scenario comparison
Raw counts, denominators, coverage, unsuitable actions, useful actions,
questions, evidence validation, latency, and fallback frequency.

## What is real versus mocked

## What failed

## Recommendation
Proceed / revise the interaction / resolve access or data dependency.
Explain what the results support and what they do not establish.
```

## 22. Paste this instruction into Codex / Claude Code

> Implement the WellAhead MVP described in this file. Read repository instructions first. Use a dedicated application directory and preserve unrelated work. Start with Slice 1 and verify Google Health and read-only Google Calendar access as early as credentials permit. Continue independent fixture-backed work if an external prerequisite is missing, while marking the corresponding live capability BLOCKED. Build the existing activity-review flow plus the narrowly scoped upcoming-day Calendar flow, not the full semester application. Use real LLM tool calling for the model smoke test, strict server-side eligibility/evidence validation, and clearly labeled isolated demo data. Run the specified checks, produce the feasibility report with PASS/FAIL/BLOCKED/NOT_RUN for every gate, and distinguish implemented behavior from fixtures and fallbacks. Do not add event-content retrieval, calendar writes, multi-agent infrastructure, public deployment, stress-prediction claims, or unsupported clinical features.

## 23. Documentation references

Checked when preparing this specification; reverify at implementation time:

- [Google Health setup and testing configuration](https://developers.google.com/health/setup)
- [Account identity and linkage](https://developers.google.com/health/migration)
- [Google Calendar FreeBusy API](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
- [Narrow Google Calendar permission scopes](https://developers.google.com/workspace/calendar/api/auth)
- [Daily steps integration](https://developers.google.com/health/data-types/steps)
- [Daily rollup API](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp)
- [Reconciled sleep API](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile)
- [Provider data-point schemas](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints)
- [Supported query filters](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list)
- [CDC activity guidance for the curated content](https://www.cdc.gov/physical-activity-basics/adding-adults/index.html)

All MVP thresholds, scope cuts, application routes, and go/no-go criteria are project decisions. The presence of documentation links does not prove API access, provider pricing, clinical approval, or product effectiveness.
