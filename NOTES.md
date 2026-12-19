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

- **A plan can start after a failed calendar check.** If the Google Calendar request fails at the moment a plan starts, the plan still starts with its timed items instead of stopping.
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
