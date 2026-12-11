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
- **Context measures.** Days may also carry `bedtime`, `wake_time`, `active_zone_minutes`, `resting_hr`, `workout_minutes` and `calories_out`, reported in `context_streams` the same way as `streams`. Bedtime is minutes after midnight of the evening before the wake date (11:30 PM = 1410, 1:10 AM = 1510), and wake time is minutes after midnight of the wake date. Both come from the same main-sleep session as `sleep_minutes`, so they need no extra permission. `active_zone_minutes` adds the fat-burn, cardio and peak zones from the `active-zone-minutes` daily roll-up, under the activity scope steps already uses. `workout_minutes` adds up the active time of the day's `exercise` sessions, under the same scope; a day with steps and no session is zero, and a day without steps is `null`. `calories_out` is whole kilocalories from the `total-calories` daily roll-up, under the same scope, kept only for days with steps because Google estimates resting calories even when the watch is off. `resting_hr` comes from `daily-resting-heart-rate` and needs the `health_metrics_and_measurements` scope, which is optional: `capabilities.heart_rate` in the session says whether it was granted, and without it `resting_hr` has no values and reports `missing_scope`. Live storage is migration 014. A failure in any of them leaves steps and sleep untouched.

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
| `start` | `{"session_id"}` | `{"status": "started", "follow_up_at"}`, with `calendar_events_added` in demo mode, or 409 `calendar_conflict` if a planned time is now busy |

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

## Schedule feedback loop

The last stage of both journeys, owned by Sreya. It runs whenever a plan time doesn't fit (`backend/app/schedule_feedback.py`, `schedule_routes.py`, migration 007; screen side `frontend/src/feedback/useScheduleLoop.ts`, used by the shared plan card on Back on track and Look ahead).

1. **Mark each item (e).** The student marks each plan item **Looks good** (feasible) or **Doesn't fit** (not feasible).
2. **Continue (i).** If everything is feasible, the button reads **Start 3-day plan** or **Start this plan**, and pressing it starts the plan and ends the journey (j). If anything doesn't fit, the button reads **Continue** and pressing it starts a round (k).
3. **Questions (a, b).** `POST /api/v1/feedback/schedule/questions` with `{"journey": "reactive" | "proactive", "session_id", "item_ids"}` sends the **first schedule feedback prompt** to the shared model. That prompt holds the infeasible items, the times already rejected and the calendar for the rest of the plan window. The model writes multiple-choice questions asking why. They open under each item, one at a time.
4. **New times (c, d).** `POST /api/v1/feedback/schedule/<round_id>/alternatives` with `{"answers": [{"question_id", "option_id", "free_text"?}]}` sends the **second schedule feedback prompt**. It holds the student's answers, the same items, the calendar, the free gaps and the other plan items. The model proposes one alternative per item. The alternatives replace those items in the stored plan, with new ids `<item>_r<round>`. The student marks them again, and the loop goes back to step 1.

How the questions and new times work:
- **COM-B phrasing.** Every "why" option names one barrier in the first person and carries `com_b`: `capability` (energy, remembering), `opportunity` (time, travel, place) or `motivation` (wanting to, mood). A "why" question must cover all three components and end with `other`. The "why" question always has a text box ("Or say it in your own words"). Each new time shows, in plain words, what it addresses: *Easier on your energy* (capability), *Fits your schedule* (opportunity) or *Easier to get started* (motivation).
- **Checks on the model's output.** Questions are kept only if they are well formed and safe (`unsafe_text`), with at most 2 per item, and every item must have a "why" question. If not, the rules write the whole step. Alternatives must parse as plan items, sit inside a free gap within the plan window, not overlap the other items, and not reuse a rejected time. Any item without a valid alternative gets a rule-based one.
- **Rules path.** Used when the model is off, fails or returns nothing usable. It asks fixed COM-B questions plus "Which time would suit you better?". Typed reasons are read with a keyword list (`classify`). It finds a slot from the answers: tired or not feeling it → a shorter version, booked or travel → at least an hour away, place → an indoor version.
- **Who wrote each step.** `source` in each reply is `model` or `rules`. `written_by` is stored per round in `schedule_rounds`.
- **Ending.** An item that has had 3 new times (`MAX_ROUNDS`, counted per item) becomes "at a time you choose". Free text that mentions feeling unwell returns `status: "safety"`.
- **Old routes.** `POST /api/v1/reactive/revise` and `POST /api/v1/proactive/revise` are still available, but the plan card no longer calls them.

## After-plan check-in

Once a started plan reaches its check-in time (7pm on the plan's last day, `reactive.follow_up_time`), **"How did the previous plan go?"** appears at the bottom of that plan's screen: Back on track for reactive plans, Look ahead for proactive ones (`backend/app/checkin.py`, `checkin_coach.py`, `checkin_routes.py`, migrations 008 and 009; screen side `frontend/src/feedback/CheckInCard.tsx`). The plan started in the run on screen is not shown; it appears as the previous plan on the next run. Demo mode shows it on the next run without waiting for the check-in time.

1. **How each item went.** For each item the student picks *Did it* or *Didn't do it* (saved as `done` or `skipped`). `POST /api/v1/feedback/outcomes` saves them, once per plan.
2. **Missed items.** A self-compassion opening line appears, then **"What got in the way?"** opens inside that item. Each option is a COM-B barrier:
   - *Something else took that time*: opportunity
   - *I was too tired*: capability
   - *I wasn't feeling it*: motivation
   - *The place or weather didn't work*: opportunity
3. **Reflection and follow-up.** After the barrier, a one-line reflection in motivational-interviewing style, then one follow-up question tied to a BCT Taxonomy v1 technique: problem solving (1.2), graded tasks (8.7), social support (3.1) or restructuring the environment (12.1). For the two reasons about timing (*Something else took that time*, *I was too tired*), the follow-up is **"Does that come up a lot?"**: *Just this time*, *Most Tuesdays* (the item's weekday) or *Most days*. The last two save **prefer not** for that activity at that part of the day (see *Timing preferences*). If that would change a saved preference, a warning shows under the question before saving (`timing.conflicts` on each check-in item).
4. **Done items.** An affirmation, then an optional "How should it go next time?" (keep it the same, a bit longer, a bit easier). Each *Did it* also counts toward learning a **prefer** (see *Timing preferences*).
5. **Suggestions.** After saving, `POST /api/v1/feedback/reflect` turns each set of answers into a suggestion for next time. Each suggestion has an if-then plan (implementation intention), a backup plan for the same barrier (coping planning), a time checked against the calendar (`fit`: `fits`, `unknown`, `no_slot` or `flexible`) and following the activity's saved preferences, and the technique it is based on. The student picks **I’ll try this** or **Not for me**; the choice is recorded and does not change later plans (`POST /api/v1/feedback/suggestions/<id>/decision`). *It's not a priority right now* drops the item, respecting autonomy. A preference saved from "Does that come up a lot?" shows on the suggestion as *Saved for future plans: …*.

| Route | Returns |
|---|---|
| `GET checkins?journey=reactive\|proactive` | Started plans with no outcomes yet, with `follow_up_at`, `due`, and each item's `timing` (`window`, `weekday`, `conflicts`) |
| `POST outcomes` | `{"status": "saved", "done", "total", "learned"}`, or `{"status": "safety", "message"}` when a note mentions illness or self-harm (nothing is stored). Body takes `journey`. |
| `GET questions` | The question catalog: opening line, barriers (label, COM-B, reflection, follow-up question and options; `Most {weekday}s` is filled in by the screen) and the done-item question |
| `POST reflect` | `reflection_id`, `com_b`, `technique`, `message`, `suggestion` (or `null`) and `saved_preferences` |
| `POST suggestions/<id>/decision` | The saved decision (`kept` or `dismissed`) |

## Timing preferences

Preferences are per activity and always soft: plans try them, and say when one couldn't be kept (`backend/app/feedback_prefs.py`, `preference_routes.py`, migration 015, which replaces 010 and 011; screen side `frontend/src/feedback/preferences.tsx`).

- **What a preference is.** An activity, a part of the day (morning 8–11, midday 11–2, afternoon 2–5, evening 5–8), and every day or one weekday, with a stance: **prefer** or **prefer not**. For example *Prefer mornings for walks* or *Prefer not Tuesday evenings for walks*. The activity comes from the plan item's title (`activity_of`): walk, run, workout, stretch, sleep, wind-down, meditation, or the item's own title.
- **Prefer not: from a reason about timing, and the student's answer.**
  - *While fixing a plan.* A "why" answer about timing (booked, travelling, too tired, won't feel like it), or a typed reason that names a part of the day, comes back in `timing_reasons` on each alternatives reply. The plan card collects them across rounds and, once the plan is confirmed (step j), asks one box: **"Does any of this come up a lot?"**, one row per item, *Just this time* preselected. A typed reason that names the item's weekday or says "always"/"usually" preselects that answer.
  - *At check-in.* The "Does that come up a lot?" follow-up (above).
  - *Just this time* saves nothing.
- **Prefer: learned from what worked.** After *Did it* on two different plans for the same activity at the same part of the day, `record_success` saves **prefer** on its own (for that weekday if both were on it). It never replaces a saved *prefer not*. The check-in says *Noted from what worked: …*.
- **Conflicts.** A weekday preference beats an every-day one for the same part of the day. For the same activity, part of the day and days, the newest wins: the screen warns before saving (`POST preferences/conflict`), and the old one moves to `previous_activity_preferences`.
- **Where they apply.** Both planning prompts get the list (`for_prompt`) with the rule. Every new plan, in both `reactive.py` and `proactive.py`, then goes through `arrange`: each timed item moves to the best free time on its own day (prefer, then neutral, then prefer not, closest to the original time). If a preference can't be kept the item keeps a time and gets a `preference_note`, shown on the plan card (*Couldn't keep "prefer mornings for walks": no free time then that day.*). The schedule loop's rule-based new times and check-in suggestions use the same order.
- **Where they show.** The profile button in the header opens **Your preferences**: current ones grouped by activity (learned ones marked), each removable, and a collapsed **Previous** list of changed or removed ones.

| Route | Body | Returns |
|---|---|---|
| `GET /api/v1/feedback/preferences` | | `{"preferences": [{"activity", "activity_label", "window", "days", "stance", "source", "label"}], "previous": [{…, "replaced_at", "replaced_by"}]}` |
| `POST /api/v1/feedback/preferences` | `{"title", "window", "days": "every" \| weekday, "stance": "prefer" \| "prefer_not"}` | The saved preference, with `replaces` when it changed one |
| `POST /api/v1/feedback/preferences/conflict` | same as above | `{"replaces": label or null}`, for the warning before saving |
| `DELETE /api/v1/feedback/preferences/<activity>/<window>/<days>` | | `{"deleted"}` or 404. The removed one moves to `previous` with `replaced_by: null`. |
| `POST /api/v1/feedback/preferences/detect` | `{"text"}` | `{"matches": [{"window", "stance"}]}` (parts of the day named in a typed reason) |

## Demo scenarios

In demo mode, `GET /api/v1/demo/scenarios` lists the disruption scenarios in `backend/app/scenarios.py` (steady week, exam crunch, back-to-back week, watch left off, under the weather, late nights out), and `PUT /api/v1/demo/scenario` with `{"scenario": "<id>"}` (or `null` for the default data) picks one for that browser session. `GET /api/v1/session` reports it as `demo_scenario`. While one is chosen, every demo read (dashboard health and calendar, baselines, Back on track, Look ahead) comes from it, so the screens agree. The edge-case scenarios (`sparse`, `denied`, `empty`) still take priority, so the testing panels can reach those paths.
