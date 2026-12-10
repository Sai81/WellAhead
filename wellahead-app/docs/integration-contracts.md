# Shared data contracts

Flask generates the typed inputs that the reactive and proactive workflows will use. Google credentials stay on the backend, encrypted in the local database. Use the existing adapters from the workflow handlers and pass the model only the scoped data needed for its current decision.

## Session and dates

- `GET /api/v1/session` returns the app mode, connection and capability flags, local date, timezone, and anti-CSRF token. Browser writes send the session cookie and `X-CSRF-Token`. `assistant.mode` is `model` when check-ins send data to a language model (with its `provider` and `model` name) and `rules` when nothing leaves the app.
- Date ranges accept `start_date` and `end_date` as `YYYY-MM-DD`. The start is included and the end is excluded. Requests accept 1 to 90 days. For the last seven completed days use today minus seven as the start and today as the end. Use the app's local date.
- API errors include a safe `error.code` and `error.message`. Source errors may instead be returned inside a successful response so a workflow can tell which data remains usable.

## Wearable records

Use `GET /api/v1/health/days` with the requested dates or call `app.health.get_health_days(user_id, start_date, end_date)` in a Flask app context. This reads the saved snapshot for that user. `POST /api/v1/health/refresh` requests Google records for a JSON date range and stores the result. The dashboard refreshes 21 completed dates on demand. A journey with a larger window can ask the backend to refresh that window before it reads.

- `days` has one row per requested day, with `date`, `steps`, and `sleep_minutes`. Steps come from the Google wearable daily rollup. Main sleep is assigned to the date the person woke up, excluding naps. A number of zero is a recorded value. `null` means there is no usable value for that day.
- Each entry in `streams` has `status`, `usable_days`, `last_success_at`, and `error_code`. `ready` means every requested date was fetched, including dates for which Google returned no record. `partial` means only some dates have been fetched, `not_fetched` means there is no snapshot for the dates, and `unavailable` means a refresh failed. `last_success_at` is the oldest fetch timestamp among the saved dates in the queried window.
- A failed page preserves previously stored values for the same metric. Each metric can complete independently. Check coverage and freshness before using a snapshot for a comparison.
- **Context measures.** Days may also carry `bedtime`, `wake_time`, `active_zone_minutes` and `resting_hr`, reported in `context_streams` the same way as `streams`. Bedtime is minutes after midnight of the evening before the wake date (11:30 PM = 1410, 1:10 AM = 1510), and wake time is minutes after midnight of the wake date. Both come from the same main-sleep session as `sleep_minutes`, so they need no extra permission. `active_zone_minutes` adds the fat-burn, cardio and peak zones from the `active-zone-minutes` daily roll-up, under the activity scope steps already uses. `resting_hr` would need the `health_metrics_and_measurements` scope, which the app does not request, so it only appears in demo data. Live storage for the first three is migration 011 (numbered after the schedule-feedback migrations 007–010 on `sreya-feedback-loop`). A failure in any of them leaves steps and sleep untouched.

[Google Health daily rollup](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp) · [Google Health reconciled data points](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile)

## Calendar availability

Use `GET /api/v1/calendar/busy` with the requested dates and an IANA `timezone`, or call `app.calendar.get_calendar_busy(user_id, start_date, end_date, timezone)` in a Flask app context.

- `status: "ready"` has a `busy` list of time intervals with RFC 3339 offsets and a `fetched_at` timestamp. Overlaps are merged within the requested date range. An empty list means the primary calendar returned no busy periods. Calendar gaps still need the user's confirmation before treating them as suitable for an activity.
- `status: "unavailable"` has `busy: null` and an `error_code`. Treat availability as unknown. Calendar failures leave the wearable snapshot usable.
- The adapter reads timestamps from the primary calendar. It does not retrieve titles, event descriptions, or attendees, and does not create events. Busy periods can help the agent ask a question about a packed day. The user's reply provides the context for what happened.

[Google Calendar FreeBusy](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)

## Personal reference and goals

`GET /api/v1/baselines` returns the reference dates and one item per metric with `usual`, `goal`, `usable_days`, `required_days`, `source_status`, and `last_success_at`. **Your usual** is the average of the reference window preceding the most recent seven completed days. The window is 14 days by default; the dashboard can also ask for 7 with `?days=7`, and both journeys follow whichever window the dashboard has selected (`reference_days`). It is `null` when the window has fewer than `required_days` usable days for the metric (10 of 14, 5 of 7). A journey comparing more than seven days should account for possible overlap with that window.

`PUT /api/v1/goals/{metric}` saves a JSON body such as `{"value": 7000}`. `DELETE` resets the goal to unset. Supported metrics are `steps` and `sleep`, with sleep expressed in minutes, and a goal must be at least 1. `usual` itself never changes when a goal is saved. Both journeys measure against the goal when one is set and against Your usual otherwise: each reactive comparison and each proactive baseline row carries `baseline` (the number used) and `basis` (`"goal"` or `"usual"`).

## Team handoff

| Journey | Inputs available for the next implementation |
|---|---|
| Reactive (Neal and Emily) | Saved wearable snapshot and personal reference. Historical busy periods for clarification, then upcoming busy periods for a proposed recovery plan. |
| Proactive (Sai) | Upcoming busy periods and the user's goals and reference values. The user can confirm or correct assumptions about the schedule. |
| Plan feedback (Sreya) | The availability result to check proposed activity times. Plan and feedback storage belong to the journey implementation. |

In demo mode, add `scenario=sparse` to a health or baseline read to test insufficient data. Calendar accepts `scenario=busy`, `empty`, or `denied`. All synthetic dates follow the app's local clock. See [sample responses](synthetic-responses.json) generated through these routes with a fixed test clock.

## Language model

`backend/app/llm.py` is the one place that talks to a model. A workflow reads `current_app.config["LLM"]`, which is `None` unless `WELLAHEAD_ASSISTANT=model`. Tests set it to a fake. `LLM.complete(prompt, schema, system=...)` returns JSON matching `schema`, or raises `ModelError` with a short `code` such as `timeout`, `unreachable`, `refused` or `invalid_json`. Every workflow therefore needs a rule-based path for `None` and for errors. Send only the scoped data the step needs, keep student-written text inside the data block of the prompt, and validate the reply before showing it. Wherever a model is used, tell the user with `session.assistant`.

## Reactive check-in (Back on track)

The **Back on track** view (`frontend/src/reactive/`, open with `#back-on-track`) calls four `POST` routes under `/api/v1/reactive`. All of them need the session cookie and `X-CSRF-Token`. Handlers live in `backend/app/reactive.py`. The routes are in `reactive_routes.py`, and the model-facing part is in `reactive_agent.py`.

| Route | Body | Returns |
|---|---|---|
| `diagnose` | `{"n_days": 3–7, "clarify": true}`, plus `health_scenario` and `calendar_scenario` in demo mode | `status` is `questions`, `plan`, `no_change` or `insufficient_data`, with `comparisons`, `window` and `reference`. When a metric is flagged it also returns `past_calendar` and a `session_id`. With questions it returns `questions_source`. |
| `answer` | `{"session_id", "answers": [{"question_id", "option_id", "free_text"?}]}` | `{"status": "plan", "plan"}` or `{"status": "safety", "message"}` |
| `revise` | `{"session_id", "item_id", "reason_id": "commute" \| "too_tired" \| "other_plans"}` | `{"item"}`, or 422 `no_alternative` |
| `start` | `{"session_id"}` | `{"status": "started", "follow_up_at"}`, or 409 `calendar_conflict` if a planned time is now busy |

- **Comparison.** The recent window is the last `n_days` completed dates (at most 7, so it never overlaps the Your usual reference window). Each metric's average over recorded days is compared with Your usual. Missing days are excluded, never counted as zero. A metric needs at least half the window recorded (minimum 2 days). It is `flagged` when the change reaches `THRESHOLDS` in `reactive.py`: 20% for steps and 10% for sleep. These are starting values for the team to tune.
- **Usual window.** `diagnose` (and `/proactive/look-ahead`) accept `reference_days`: `7` or `14`, default 14. The frontend sends the choice made on the dashboard, remembered in the browser, so all three screens compare against the same usual. The response's `reference` includes `reference_days`.
- **Context measures.** `context_measures` lists bedtime, wake time, Active Zone Minutes and resting heart rate (whichever the source has) with `recent`, `usual`, a plain-difference `change` and a day-by-day `history`. They are charted and passed to the agent as averages (no history), but they are never `flagged` and never start a check-in.
- **Calendar categories.** Busy blocks keep `category` when the source has one (demo data only: freeBusy gives times and nothing else), so Back on track can draw the dashboard's stacked chart.
- **Charts.** Each comparison also carries `history`: every date from the start of the Your usual window to yesterday, as `{date, value, period}`, where `period` is `usual`, `recent` or `between` (dates in neither window when `n_days` is under 7). Missing values stay `null`. The frontend charts it (`frontend/src/reactive/charts/`). It is left out of the agent's context, so prompts are unchanged.
- **Calendars.** `past_calendar` and `plan.calendar` group busy periods by local date (`days[].busy`, `busy_minutes`). Busy periods that cross midnight are split. `days: null` means the calendar is unavailable. The plan then uses items without fixed times.
- **Agent.** `first_prompt` and `second_prompt` in `reactive_agent.py` are the two reactive prompts. `RuleBasedAgent` is the deterministic agent used by default and in tests. With `WELLAHEAD_ASSISTANT=model` the app uses `LLMAgent`, which sends the prompts to the shared model and hands a step to the rules when the model is unreachable, declines, or returns nothing usable. `questions_source` and `plan.source` say which of the two wrote each step: `model` or `rules`. To use a different agent, set `app.config["REACTIVE_AGENT"]` to an object with `follow_up_questions`, `recovery_plan` and `revise_item`. Agent output is validated before use. Invalid or duplicate questions are dropped, with at most 2 kept, and each must offer an `other` option. Plan items are dropped if they fall outside the 3-day window, overlap a busy period, or run longer than 60 minutes. `plan.dropped` counts the removed items.
- **Safety.** An `unwell` answer, or free text that mentions illness or self-harm, returns `status: "safety"` with a fixed, reviewed message and no plan. Wording is checked in the other direction too: a question or plan item that mentions a diagnosis, medication, supplements, dieting, a guarantee, self-harm or a link is dropped, whoever wrote it (`UNSAFE_OUTPUT` in `reactive.py`).
- **Storage.** Sessions are stored in `reactive_sessions` (migration 005) and scoped to the user. Each one records the context sent to the agent, the answers, the plan, and when it started, for the evaluation and for later follow-up. `context.written_by` records whether the model or the rules wrote each step, and why the rules stepped in.
- **Evaluation.** In demo mode, **Testing options** on the page switches off clarification (`clarify: false` goes straight to a plan) and selects the synthetic scenarios.

## Demo scenarios

In demo mode, `GET /api/v1/demo/scenarios` lists the disruption scenarios in `backend/app/scenarios.py` (steady week, exam crunch, back-to-back week, watch left off, under the weather, late nights out), and `PUT /api/v1/demo/scenario` with `{"scenario": "<id>"}` (or `null` for the default data) picks one for that browser session. `GET /api/v1/session` reports it as `demo_scenario`. While one is chosen, every demo read (dashboard health and calendar, baselines, Back on track, Look ahead) comes from it, so the screens agree. The edge-case scenarios (`sparse`, `denied`, `empty`) still take priority, so the testing panels can reach those paths.
