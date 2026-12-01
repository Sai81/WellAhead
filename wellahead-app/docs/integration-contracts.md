# Shared data contracts

Flask generates the typed inputs that the reactive and proactive workflows will use. Google credentials stay on the backend, encrypted in the local database. Use the existing adapters from the workflow handlers and pass the model only the scoped data needed for its current decision.

## Session and dates

- `GET /api/v1/session` returns the app mode, connection and capability flags, local date, timezone, and anti-CSRF token. Browser writes send the session cookie and `X-CSRF-Token`.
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
