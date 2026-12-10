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

[Google Health daily rollup](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp) · [Google Health reconciled data points](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile)

## Calendar availability

Use `GET /api/v1/calendar/busy` with the requested dates and an IANA `timezone`, or call `app.calendar.get_calendar_busy(user_id, start_date, end_date, timezone)` in a Flask app context.

- `status: "ready"` has a `busy` list of time intervals with RFC 3339 offsets and a `fetched_at` timestamp. Overlaps are merged within the requested date range. An empty list means the primary calendar returned no busy periods. Calendar gaps still need the user's confirmation before treating them as suitable for an activity.
- `status: "unavailable"` has `busy: null` and an `error_code`. Treat availability as unknown. Calendar failures leave the wearable snapshot usable.
- The adapter reads timestamps from the primary calendar. It does not retrieve titles, event descriptions, or attendees, and does not create events. Busy periods can help the agent ask a question about a packed day. The user's reply provides the context for what happened.

[Google Calendar FreeBusy](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)

## Personal reference and goals

`GET /api/v1/baselines` returns the reference dates and one item per metric with `usual`, `goal`, `usable_days`, `required_days`, `source_status`, and `last_success_at`. **Your usual** is the median of the 14-day reference window preceding the most recent seven completed days. It is `null` when the window has fewer than 10 usable days for the metric. The reference window is fixed. A journey comparing more than seven days should account for possible overlap with that window.

`PUT /api/v1/goals/{metric}` saves a JSON body such as `{"value": 7000}`. `DELETE` resets the goal to unset. Supported metrics are `steps` and `sleep`, with sleep expressed in minutes. A goal is a user preference. The workflow compares recorded changes with the derived reference and uses goals when discussing plans.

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
- **Ending.** After 3 rounds (`MAX_ROUNDS`), remaining items become "at a time you choose". Free text that mentions feeling unwell returns `status: "safety"`.
- **Old routes.** `POST /api/v1/reactive/revise` and `POST /api/v1/proactive/revise` are still available, but the plan card no longer calls them.
