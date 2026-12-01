# WellAhead Flask and React foundation

The shared app reads daily steps and main sleep from Google Health, reads busy periods from the primary Google Calendar, and stores each user's personal goals in SQLite. The dashboard shows recent records, a reference value called **Your usual**, separate editable goals, and calendar availability. The reactive and proactive journeys will build on these [integration contracts](docs/integration-contracts.md).

## Run locally

Install Python 3.12 or later with `uv`, and Node.js 22 or later with npm. From `wellahead-app/`:

```sh
make setup
```

In separate terminals, run `make dev-api` and `make dev-web`. Open [the dashboard](http://localhost:5173). By default the app runs with labeled synthetic data. You can edit and reset a goal or look up a date range in Calendar availability. Local databases live under the ignored `var/` directory.

```sh
make lint test build
cd frontend
npx playwright install chromium
cd ..
make e2e
```

Backend tests simulate Google responses, including rejected OAuth state, a failed health page, and unavailable calendar data. The browser test uses a temporary synthetic database.

## Connect a Google tester account

1. In the team's Google Cloud project, enable the Google Health and Google Calendar APIs. Use a Web application OAuth client, register `http://localhost:5173/api/v1/google/callback` as an authorized redirect URI, and add the Fitbit-linked Google account as an OAuth test user if the consent screen is in Testing. Keep the port and hostname aligned with the URL you open in the browser. [Google OAuth setup](https://developers.google.com/identity/protocols/oauth2/web-server)
2. Copy `.env.example` to `.env` in `wellahead-app/`. Set `WELLAHEAD_MODE=live`, `WELLAHEAD_TIMEZONE` to your timezone, and the Google client ID and secret. Generate independent secrets for `FLASK_SECRET_KEY` and `TOKEN_ENCRYPTION_KEY` using the following commands from `wellahead-app/backend/`. Keep the encryption key stable so the app can decrypt previously saved credentials.

   ```sh
   uv run --locked python -c 'import secrets; print(secrets.token_hex(32))'
   uv run --locked python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
   ```

3. Restart Flask. Open the dashboard and select **Connect Google** using the account that owns the test records. On return, check the permissions the app displays. Select **Refresh health data** to request the last 21 completed dates. The table shows the imported values and whether each source has been fetched.
4. Open **Calendar availability** and check a known busy period in a past date range and an upcoming one. Compare the returned times with the account's primary calendar. Test an empty range as well.
5. On a later visit after the access token expires, run both reads again to check that the app can refresh credentials. Make a note of which checks passed without recording tokens or private calendar and health data.

Google Health rejects access tokens that also carry Calendar permission. WellAhead uses the existing grant to obtain a Health-only access token and keeps Calendar permission on the original grant. [Google Health error catalog](https://developers.google.com/health/reference/rest/v4/errors)

The Flask and Vite development servers are intended for local use. The automated checks use synthetic data, so run this live walkthrough when changing the OAuth or provider setup.
