# WellAhead

WellAhead is a calendar-aware personal health assistant for college students. It reads a student's Fitbit data (steps, sleep, bedtime, wake time, Active Zone Minutes, workouts, calories and resting heart rate) and their Google Calendar busy times, notices when a routine drifts from the student's own usual, asks what changed, and suggests small activities that fit into their free time.

Team: Emily Ta, Neal Prakash, Pramika Garg, Sai Srivatsa, Sreya Chakraborty (COMS 4995 / BINF 4070, Personal Health Agents, Fall 2026).

**In this submission**

- **Code and configuration:** `wellahead-app/` (backend, frontend, database migrations, tests, synthetic sample data) and the settings template `wellahead-app/.env.example`. The repository is also public on GitHub: <https://github.com/Sai81/WellAhead>.
- **This README:** overview, then setup and running instructions for all three modes.
- **[TESTING.md](TESTING.md):** example inputs and what to expect, scenario by scenario, plus the sample data and the Claude prompts.
- **[NOTES.md](NOTES.md):** what is implemented, simulated or planned, known limitations, external dependencies and the [SQLite data model](NOTES.md#data-model).

## What it does

WellAhead has two journeys and a feedback loop:

- **Back on track** compares the last 3 to 7 days with the student's usual (a selectable 7- or 14-day reference window ending before the most recent week) or a goal they set. It flags measures that moved past a threshold, asks up to three multiple-choice follow-up questions, and then proposes a small 3-day plan that avoids known busy times.
- **Look ahead** reads the next 3 to 14 days of the calendar, marks heavy, squeezed, late and early days, says which routines could slip, asks whether the student agrees, and proposes a small plan before the busy stretch.
- **After a plan**, a short check-in records what was done, skipped or didn't fit, and saves timing preferences that shape the next plan. Any plan item can be marked "Doesn't fit" to get a new time.

The app's own code decides every fact: thresholds, free times, calendar conflicts and safety routing. A language model, when turned on, only writes the wording of questions and plans, and every reply is checked before it is shown. If the model is off or its reply fails a check, built-in rules write that step instead. Saying you feel unwell, or describing symptoms, stops the check-in and points to campus health services instead of a plan.

## How it is built

| Part | Technology |
| --- | --- |
| Web app | React 19, TypeScript, Vite (`wellahead-app/frontend`) |
| Backend | Python 3.12, Flask 3, Pydantic (`wellahead-app/backend/app`) |
| Data | SQLite: 16 tables created by 15 numbered migrations (`backend/app/migrations`) |
| Health data | Google Health API (Fitbit), read-only |
| Calendar | Google Calendar free/busy API: busy times only, never event details |
| Sign-in | Google OAuth 2.0 (Authlib); tokens encrypted with Fernet |
| Language model (optional) | Claude Opus 5.5 through the Anthropic Python SDK |
| Tests | 183 pytest backend tests, 24 Playwright browser tests |

Key backend files: `reactive.py` (Back on track), `proactive.py` (Look ahead), `schedule_feedback.py` ("Doesn't fit"), `checkin.py` and `checkin_coach.py` (after-plan check-in), `health.py` and `google_health.py` (Fitbit), `calendar.py` (busy times), `llm.py` (Claude client), `db.py` and `migrations/` (database).

The [data model](NOTES.md#data-model) describes the normalized health time series, calendar and journey records, preference storage and the reference baseline query. The [database inspection examples](TESTING.md#9-inspecting-the-database) work in demo mode.

## Three ways to run it

| Mode | What it uses | What you need |
| --- | --- | --- |
| 1. Demo | Built-in synthetic students and calendars; built-in rules write questions and plans | Nothing beyond the tools below |
| 2. Demo + Claude | The same synthetic data; Claude writes questions and plans | An Anthropic API key or `ant auth login` |
| 3. Live | Your own Fitbit and Google Calendar | Your own Google Cloud project and a Fitbit linked to a personal Google account |

Start with Mode 1. It needs no accounts and shows every feature.

### Requirements

| Tool | Version | Check with |
| --- | --- | --- |
| Git | Any | `git --version` |
| Python | 3.12 or later | `python3 --version` |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | Any recent | `uv --version` |
| [Node.js](https://nodejs.org/) with npm | 22 or later | `node --version` |

macOS and Linux include `make`. On Windows, use the commands listed under [Windows](#windows) instead.

### Setup (all modes)

If you received this as a ZIP, unzip it and open a terminal in the unzipped folder. Otherwise clone the repository:

```bash
git clone https://github.com/Sai81/WellAhead.git
cd WellAhead
```

Then install everything:

```bash
cd wellahead-app
make setup
```

This installs the backend's Python packages with uv and the web app's packages with npm. It takes a minute or two the first time. npm may print package audit warnings; the app still runs.

### Mode 1: Demo with built-in rules

1. Create your settings file from the example, in `wellahead-app/` (on Windows, `copy .env.example .env`):

   ```bash
   cp .env.example .env
   ```

   It is set for demo mode with the built-in rules and the `America/New_York` time zone. If you are elsewhere, change `WELLAHEAD_TIMEZONE` to your own [time zone name](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones) so "today" matches your clock. Without a `.env` file the app still runs in demo mode, but in UTC.

2. Start the backend from `wellahead-app/`:

   ```bash
   make dev-api
   ```

3. In a second terminal, start the web app from `wellahead-app/`:

   ```bash
   make dev-web
   ```

4. Open <http://localhost:5173>.

Leave both terminals open, and press Ctrl+C in each to stop. Pick a scenario from the **Synthetic demo data** menu at the top right, then follow [TESTING.md](TESTING.md). Demo check-ins and plans are saved in `wellahead-app/var/demo.db`; delete that file while the backend is stopped to start fresh.

### Mode 2: Demo with Claude

1. Give the backend Anthropic credentials in one of two ways:
   - Sign in with the Anthropic command-line tool: `ant auth login` (on macOS, install it with `brew install anthropics/tap/ant`).
   - Or create an API key in the [Claude Console](https://console.anthropic.com/).
2. In `wellahead-app/.env` (created in Mode 1), change `WELLAHEAD_ASSISTANT=rules` to:

   ```bash
   WELLAHEAD_ASSISTANT=model
   ```

   If you made an API key, also remove the `#` before `ANTHROPIC_API_KEY=` and paste your key after the `=`. If you used `ant auth login`, leave that line commented out, because an empty key hides the sign-in.

3. Start the backend and web app as in Mode 1. If the backend was running, restart it so it reads the new settings.

Back on track and Look ahead then show a note naming the model and listing what a check-in sends it. Each check-in step makes one request to Claude, billed to your key's Claude Console organization. Only synthetic data is sent in demo mode. If Claude is unreachable or rejects the key, each step falls back to the built-in rules and the backend terminal prints "Using the rules instead." `WELLAHEAD_MODEL` chooses a different model. Remove the `WELLAHEAD_ASSISTANT` line to go back to Mode 1.

### Mode 3: Live with your own Google Cloud project

Live mode reads your real Fitbit data and calendar busy times. Because the Google Health permissions are restricted, Google only lets an unverified app sign in accounts listed as test users, so each tester sets up their own Google Cloud project. It takes about 15 minutes.

**What you need**

- A **personal** Google account (for example `@gmail.com`). University and other Google Workspace accounts don't work with the Google Health API.
- That account signed in to the Google Health (Fitbit) app with a Fitbit account [migrated to Google](https://support.google.com/fitbit/answer/14237024), and a Fitbit device or compatible watch with recent data.
- Google Calendar on the same account.

**A. Create the Google Cloud project**

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a new project, for example `wellahead-local`.
2. Go to **APIs & Services > Library** and enable both **Google Health API** (`health.googleapis.com`) and **Google Calendar API**.
3. Go to **Google Auth Platform**. If asked to get started, enter an app name (for example `WellAhead local`) and your email, choose audience **External**, and finish the wizard.
4. On **Audience**, keep the publishing status as **Testing**. Under **Test users**, select **Add users**, add your personal Google account, and save.
5. On **Data Access**, select **Add or remove scopes**, add these four scopes (paste them under "Manually add scopes" if they are not listed), then select **Update** and **Save**:

   ```text
   https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly
   https://www.googleapis.com/auth/googlehealth.sleep.readonly
   https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly
   https://www.googleapis.com/auth/calendar.freebusy
   ```

6. On **Clients**, select **Create client**, choose **Web application**, and under **Authorized redirect URIs** add exactly:

   ```text
   http://localhost:5173/api/v1/google/callback
   ```

   Create it and copy the **Client ID** and **Client secret**.

**B. Configure WellAhead**

1. From `wellahead-app/backend/`, generate two secrets:

   ```bash
   uv run --locked python -c 'import secrets; print(secrets.token_hex(32))'
   ```

   ```bash
   uv run --locked python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
   ```

2. In `wellahead-app/.env` (copy it from `.env.example` as in Mode 1 if you haven't), set these lines to your own values. Keep the encryption key unchanged afterwards, or saved sign-ins can't be read.

   ```bash
   WELLAHEAD_MODE=live
   GOOGLE_CLIENT_ID=your-client-id
   GOOGLE_CLIENT_SECRET=your-client-secret
   FLASK_SECRET_KEY=first-generated-value
   TOKEN_ENCRYPTION_KEY=second-generated-value
   ```

   Leave `GOOGLE_REDIRECT_URI` as it is, and check that `WELLAHEAD_TIMEZONE` is your time zone. `WELLAHEAD_ASSISTANT=rules` keeps everything on your computer; change it to `model` as in Mode 2 to have Claude write the wording, which sends your daily measures, busy times and answers to Anthropic. Do not set `WELLAHEAD_TODAY` in live mode.

**C. Run and connect**

1. Start `make dev-api` and `make dev-web` as in Mode 1, then open <http://localhost:5173>. Use `localhost` exactly; `127.0.0.1` breaks the Google sign-in.
2. Select **Connect Google** and sign in with your test-user account. Google warns that the app isn't verified, which is expected for a test app: continue, and allow every permission. Heart rate is optional.
3. Back on the dashboard, select **Refresh health data**. This saves the last 21 days of Fitbit data.
4. Run **Back on track** and **Look ahead**.

Notes for live mode:

- Fitbit data updates only when you select **Refresh health data**. Calendar busy times are read fresh at each step.
- Back on track needs at least 4 of the last 7 days and 10 of the 14 days before them; otherwise it says there isn't enough data.
- Google ends sign-ins after 7 days while the project is in Testing. Select **Connect Google** again when that happens.
- WellAhead never writes to your Google Calendar. Live data is stored only on your computer, in `wellahead-app/var/live.db`.

### Running demo and live side by side (optional)

Live mode must use port 5173 to match the redirect URI, so run the demo on other ports. With `WELLAHEAD_MODE=live` in `.env`, start these in two more terminals from `wellahead-app/`, then open <http://localhost:5174>:

```bash
cd backend && WELLAHEAD_MODE=demo uv run --locked python -m app.dev --port 8001
```

```bash
cd frontend && VITE_API_TARGET=http://127.0.0.1:8001 npm run dev -- --port 5174
```

### Windows

Run these from `wellahead-app/` instead of the `make` commands. Setup, once:

```bash
cd backend
uv sync --locked
cd ..\frontend
npm ci
```

Then start the backend and the web app in two terminals:

```bash
cd backend
uv run --locked python -m app.dev
```

```bash
cd frontend
npm run dev
```

## Automated tests

From `wellahead-app/`:

```bash
WELLAHEAD_MODE=demo WELLAHEAD_ASSISTANT=rules make test
```

This runs the 183 backend tests against a temporary database, with simulated Google and Claude responses, so it makes no network calls. The two settings at the start override a live or Claude `.env`, which would otherwise make some tests fail; with no `.env` or the unchanged example, plain `make test` works too. The browser tests need Playwright's Chromium once:

```bash
cd frontend && npx playwright install chromium && cd .. && make e2e
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| The page loads but shows no data or an error | The backend isn't running. Start `make dev-api` in a second terminal. |
| "Port 5173 is already in use", or the backend won't start on port 8000 | Another copy is running. Stop it with Ctrl+C in its terminal. |
| Dates look one day ahead | Set `WELLAHEAD_TIMEZONE` in `.env` and restart the backend. |
| "WELLAHEAD_ASSISTANT=model needs Anthropic credentials" | Add `ANTHROPIC_API_KEY` or run `ant auth login`, or remove the `WELLAHEAD_ASSISTANT` line. |
| Google says `redirect_uri_mismatch` | The redirect URI in your OAuth client must be exactly `http://localhost:5173/api/v1/google/callback`, and you must open the app at `http://localhost:5173`. |
| Google says the app is blocked or you aren't a tester | Add your account under **Audience > Test users**, and use a personal Google account. |
| Live dashboard shows no Fitbit values | Select **Refresh health data**, and check that the Google Health app shows recent data for the same account. |

More developer detail is in [wellahead-app/README.md](wellahead-app/README.md) and the API contracts in [wellahead-app/docs/integration-contracts.md](wellahead-app/docs/integration-contracts.md).

No API keys, passwords, OAuth secrets or real health data are included in this repository. Every tester supplies their own.
