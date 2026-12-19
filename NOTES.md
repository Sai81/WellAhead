# Notes: scope, limitations and dependencies

## What is implemented, simulated or planned

| Feature | Status |
| --- | --- |
| Google sign-in, Fitbit sync of eight daily measures, Google Calendar free/busy reads | Implemented (live mode) |
| Back on track, Look ahead, "Doesn't fit", after-plan check-in, saved timing preferences | Implemented (demo and live) |
| Claude writing questions and plans, with built-in rules as a fallback for every step | Implemented (optional) |
| Safety exit for feeling unwell, symptoms and crisis language; filter on model output | Implemented |
| Synthetic students and calendars (six scenarios plus default sample data) | Simulated (demo mode) |
| Adding a started plan to a calendar | Simulated: demo mode books items on the synthetic calendar. Live mode never writes to Google Calendar. |
| "How did the previous plan go?" shown right after starting a plan | Demo shortcut; live mode waits for the follow-up time |
| Automatic background Fitbit sync | Planned; Fitbit data syncs when the student selects **Refresh health data** |
| Hosted deployment, Google app verification for public sign-in | Planned |
| Account deletion, data export, token revocation | Planned |

We checked live mode end to end on 18 December 2026 with a real Fitbit and Google Calendar account: every live feature made its Google Health or Calendar requests, and all 20 succeeded.

## Known limitations

- **Calendar availability can change after a plan starts.** Both journeys recheck availability immediately before starting. If the check fails, timed plans remain pending until the calendar can be read again. Flexible, untimed suggestions can still start.
- **Health values are not encrypted in the database.** OAuth tokens are encrypted; daily health values are stored as plain numbers in the local SQLite file.
- **Safety checks use word lists.** They catch common symptom and crisis phrases but can miss others. WellAhead is a wellness tool, not a medical one, and never diagnoses.
- **Personal baselines need history.** Back on track needs at least 4 recorded days in the last 7 and 10 in the 14 days before. New users see "not enough data".
- **Google testing limits.** While the Google Cloud project is in Testing, only listed test users can sign in, and sign-ins expire after 7 days. Public access would need Google's app verification and a security assessment because the Google Health scopes are restricted.
- **Calendar meaning is hidden by design.** WellAhead only sees busy times, so it asks the student what an event was rather than guessing.
- **Local development servers.** The Flask and Vite servers are for running on your own computer, not for public hosting.

## External dependencies

| Dependency | Needed for | Notes |
| --- | --- | --- |
| Python 3.12+, uv, Node.js 22+, npm | All modes | Installed by `make setup`; versions are pinned by `uv.lock` and `package-lock.json` |
| Google Health API | Live mode | Reads Fitbit data; needs a personal Google account linked to Fitbit |
| Google Calendar API (free/busy) | Live mode | Busy times only |
| Google OAuth 2.0 | Live mode | Each tester uses their own Google Cloud project and OAuth client |
| Anthropic API (Claude) | Mode 2, optionally live | Optional; every feature also runs on the built-in rules |

## Data and privacy

- **Stored** (in `wellahead-app/var/<mode>.db`, on your computer only): one value per measure per day, the time and result of the last Fitbit sync, the encrypted Google token, goals, and each check-in's flagged changes, busy times, free gaps, questions, answers and plan, plus plan outcomes, reflections and timing preferences.
- **Never stored**: raw API responses, calendar event titles, places or guests, and the prompts sent to Claude. Server logs contain no health or calendar values.
- **Sent to Claude** (Mode 2, or live with Claude on): daily measures and their usual, goals, busy times, timing preferences and the student's answers. No name, email or user ID.
- **Not included in this submission**: API keys, OAuth client secrets, passwords or real health data. `.env` files and the `var/` databases are excluded by `.gitignore`.

## Data model

SQLite holds 16 application tables after 15 numbered migrations. Foreign keys link user-specific records to their accounts, and queries filter by the authenticated user's ID. Health and calendar evidence are integrated into the same database through the journey records. Live mode stores calendar availability within those records, while demo mode also stores bookings in a dedicated table.

| Purpose | Tables and key fields |
| --- | --- |
| Users and authentication | `users` (`id`, unique `google_subject`), `google_connections` (`user_id`, `generation`, `encrypted_token`), `pending_google_consent` (`id`, `expires_at`), `browser_sessions` (`id`, `data`, `expires_at`). |
| Health time series and goals | `health_days` (primary key: `user_id`, `metric`, `day`; `value`, `fetched_at`), `health_attempts` (primary key: `user_id`, `metric`; requested date range, attempt time and error), `goals` (primary key: `user_id`, `metric`; target `value`). |
| Calendar | `demo_calendar_events` (primary key: `user_id`, `session_id`, `item_id`; start and end timestamps). Live busy intervals are stored in the reactive and proactive session context and plan. |
| Journeys and plans | `reactive_sessions`, `proactive_sessions` (`id`, `user_id`, `status`, `context`, answers or feedback, `plan`); `schedule_rounds` (`user_id`, `journey`, `session_id`, `round`, questions, answers, alternatives); `plan_feedback` and `plan_reflections` (session and item IDs, decisions, outcomes and follow-up responses). |
| Preferences and memory | `activity_preferences` (primary key: user, activity, time window and days; stance, source); `previous_activity_preferences` (replaced preferences); `activity_successes` (completed activities by user, plan, time window and weekday). |

The health table stores a long-format daily time series, one row per user, metric and date. Its composite key supports date range retrieval and an upsert on refresh without duplicating readings. A missing reading is `NULL`, while a recorded zero is retained. Bedtime and wake time are stored as clock minutes. Units follow the shared metric contract.

Each journey stores its context and plan as JSON because the evidence, questions, answers, calendar intervals and proposed activities form variable-length nested records. Keeping them attached to the session preserves the evidence used for a recommendation even if a later refresh changes the source data. Session IDs, user IDs and statuses remain relational columns for filtering, ownership checks and lifecycle updates. SQLite's JSON functions allow inspection of the nested records without reconstructing the whole workflow.

### Calculating the reference baseline

The default 14-day reference interval is `[today - 21 days, today - 7 days)`, excluding the most recent week to avoid including the disruption being assessed. The actual implementation retrieves the date range from `health_days` in `health.py` and computes the mean of recorded values in `baselines.py`. At least 10 recorded days are required. A 7-day reference option requires at least five days. For the default window, this SQL expresses the same calculation for metrics with stored rows (bind `:user_id` to the current user's ID and `:today` to their local ISO date):

```sql
SELECT metric, COUNT(value) AS recorded_days,
       CASE WHEN COUNT(value) >= 10 THEN ROUND(AVG(value), 1) END AS usual
FROM health_days
WHERE user_id = :user_id
  AND day >= date(:today, '-21 days')
  AND day < date(:today, '-7 days')
GROUP BY metric;
```

`COUNT(value)` and `AVG(value)` ignore `NULL`, and the half-open date range prevents including the latest seven completed days. The application also returns metrics without any stored rows as unavailable. An explicit goal overrides the usual value for disruption comparisons.

In demo mode, health values are generated on demand and `health_days` is intentionally empty. The same baseline calculations run over generated values, while sessions, plans, calendar bookings and preferences are persisted normally. [TESTING.md, section 9](TESTING.md#9-inspecting-the-database) contains queries that show integrated evidence and persisted state in a credential-free demo.
