from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from conftest import connect_fixture, csrf_headers
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc import jwt
from joserfc.jwk import RSAKey

from app.db import transaction
from app.oauth import JWKS_URL, TOKEN_URL, TokenVault
from app.provider import ACTIVITY_SCOPE, CALENDAR_SCOPE, SLEEP_SCOPE

RANGE = {"start_date": "2026-11-27", "end_date": "2026-11-30"}


def test_google_callback_validates_and_consumes_state_then_stores_encrypted_grant(
    live_factory, clock
):
    signing_key = RSAKey.import_key(rsa.generate_private_key(public_exponent=65537, key_size=2048))
    statements = {}
    exchanges = []

    def google(request):
        if str(request.url) == TOKEN_URL:
            exchanges.append(parse_qs(request.content.decode()))
            now = int(clock[0].timestamp())
            identity = jwt.encode(
                {"alg": "RS256"},
                {
                    "sub": "student-1",
                    "iss": "https://accounts.google.com",
                    "aud": "fictional-client",
                    "iat": now,
                    "exp": now + 60,
                    "nonce": statements["nonce"][0],
                },
                signing_key,
            )
            return httpx.Response(
                200,
                json={
                    "access_token": "fictional-access",
                    "refresh_token": "fictional-refresh",
                    "id_token": identity,
                    "scope": ACTIVITY_SCOPE,
                    "expires_in": 3600,
                },
            )
        assert str(request.url) == JWKS_URL
        return httpx.Response(200, json={"keys": [signing_key.as_dict(private=False)]})

    app = live_factory(google)
    browser = app.test_client()
    url = "/api/v1/google/connect"
    callback = "/api/v1/google/callback"

    def consent():
        response = browser.post(url, headers=csrf_headers(browser))
        statements.update(parse_qs(urlsplit(response.json["authorization_url"]).query))
        assert statements["code_challenge_method"] == ["S256"]

    assert browser.post(url).status_code == 403
    consent()
    assert (
        "connection=failed"
        in browser.get(
            callback,
            query_string={
                "code": "fictional-code",
                "state": "incorrect",
            },
        ).location
    )
    assert not exchanges
    consent()
    cookie_name = app.config["SESSION_COOKIE_NAME"]
    before_consent = browser.get_cookie(cookie_name)
    query = {"code": "fictional-code", "state": statements["state"][0]}
    response = browser.get(callback, query_string=query)
    assert response.status_code == 303 and "failed" not in response.location
    assert "fictional-access" not in response.headers["Set-Cookie"]
    assert browser.get_cookie(cookie_name).value != before_consent.value
    old_browser = app.test_client()
    old_browser.set_cookie(cookie_name, before_consent.value)
    assert old_browser.get("/api/v1/session").json["connected"] is False
    assert len(exchanges) == 1 and exchanges[0]["code_verifier"]
    assert browser.get("/api/v1/session").json["capabilities"] == {
        "steps": True,
        "sleep": False,
        "calendar": False,
    }
    assert "connection=failed" in browser.get(callback, query_string=query).location
    assert len(exchanges) == 1
    with transaction(app.config["DATABASE"]) as db:
        stored = db.execute("SELECT encrypted_token FROM google_connections").fetchone()[0]
    assert "fictional-refresh" not in stored
    assert (
        TokenVault(app.config["TOKEN_KEY"]).decrypt(stored)["refresh_token"] == "fictional-refresh"
    )


@pytest.mark.parametrize("calendar_granted", [False, True])
def test_refresh_is_atomic_per_stream_and_retains_zeroes_and_last_good_sleep(
    live_factory, clock, calendar_granted
):
    failure = [False]
    seen = []

    def google(request):
        if str(request.url) == TOKEN_URL:
            seen.append("refresh")
            form = parse_qs(request.content.decode())
            expected = (
                [" ".join(sorted([ACTIVITY_SCOPE, SLEEP_SCOPE]))] if calendar_granted else None
            )
            assert form.get("scope") == expected
            return httpx.Response(200, json={"access_token": "renewed", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer renewed"
        if request.url.path.endswith("/identity"):
            return httpx.Response(200, json={"healthUserId": "fixture"})
        if request.url.path.endswith("dailyRollUp"):
            return httpx.Response(
                200,
                json={
                    "rollupDataPoints": [
                        {
                            "civilStartTime": {"date": {"year": 2026, "month": 11, "day": 27}},
                            "steps": {"countSum": "0"},
                        },
                    ]
                },
            )
        assert request.url.path.endswith("sleep/dataPoints:reconcile")
        if request.url.params.get("pageToken"):
            return httpx.Response(503) if failure[0] else httpx.Response(200, json={})
        return httpx.Response(
            200,
            json={
                "nextPageToken": "more",
                "dataPoints": [
                    {
                        "sleep": {
                            "interval": {
                                "startTime": "2026-11-26T23:00:00Z",
                                "endTime": "2026-11-27T07:00:00Z",
                                "startUtcOffset": "0s",
                                "endUtcOffset": "0s",
                            },
                            "metadata": {"processed": True, "mainSleep": True},
                            "summary": {"minutesAsleep": 500 if failure[0] else 420},
                        }
                    },
                ],
            },
        )

    app = live_factory(google)
    browser = app.test_client()
    scopes = [ACTIVITY_SCOPE, SLEEP_SCOPE]
    if calendar_granted:
        scopes.append(CALENDAR_SCOPE)
    connect_fixture(app, browser, scopes, expired=not calendar_granted)
    headers = csrf_headers(browser)
    refresh = "/api/v1/health/refresh"
    first = browser.post(refresh, json=RANGE, headers=headers).json
    # Bedtime and wake time come from the same sleep session: 11 PM and 7 AM.
    assert first["days"][0] == {
        "date": "2026-11-27", "steps": 0, "sleep_minutes": 420,
        "bedtime": 1380, "wake_time": 420, "active_zone_minutes": None,
    }
    # This mock answers every daily roll-up with steps, so Active Zone Minutes fails on its own
    # while steps and sleep still save.
    assert first["context_streams"]["active_zone_minutes"]["error_code"] == "invalid_provider_data"
    assert first["streams"]["steps"]["error_code"] is None
    assert first["days"][1]["steps"] is None
    assert first["streams"]["steps"]["usable_days"] == 1
    clock[0] += timedelta(minutes=5)
    failure[0] = True
    second = browser.post(refresh, json=RANGE, headers=headers).json
    assert second["days"] == first["days"]
    assert (
        second["streams"]["steps"]["last_success_at"] > first["streams"]["steps"]["last_success_at"]
    )
    assert second["streams"]["sleep"] == {
        **first["streams"]["sleep"],
        "status": "unavailable",
        "error_code": "provider_unavailable",
    }
    assert seen == ["refresh"]
    assert browser.get("/api/v1/session").json["capabilities"]["calendar"] is calendar_granted
    assert browser.get("/api/v1/health/days", query_string=RANGE).json == second
    assert app.test_client().get("/api/v1/health/days", query_string=RANGE).status_code == 401


def test_context_measures_parse_bedtime_wake_and_active_zone_minutes():
    from datetime import date

    from app.contracts import DateRange
    from app.google_health import get_active_zone_minutes, get_sleep

    window = DateRange(start_date=date(2026, 11, 27), end_date=date(2026, 11, 29))

    class Fake:
        token = None

        def request(self, method, url, **kwargs):
            if url.endswith("dailyRollUp"):
                return {"rollupDataPoints": [
                    {"civilStartTime": {"date": {"year": 2026, "month": 11, "day": 27}},
                     "activeZoneMinutes": {"sumInFatBurnHeartZone": "12",
                                           "sumInCardioHeartZone": "20"}},
                ]}
            # A night that ends after midnight local time, in New York (UTC-5).
            return {"dataPoints": [{"sleep": {
                "interval": {"startTime": "2026-11-28T06:10:00Z", "endTime": "2026-11-28T13:30:00Z",
                             "startUtcOffset": "-18000s", "endUtcOffset": "-18000s"},
                "metadata": {"processed": True, "mainSleep": True},
                "summary": {"minutesAsleep": 410},
            }}]}

    assert get_active_zone_minutes(Fake(), window) == {"2026-11-27": 32}
    timing = get_sleep(Fake(), window)
    assert timing["sleep"] == {"2026-11-28": 410}
    assert timing["bedtime"] == {"2026-11-28": 1510}  # 1:10 AM
    assert timing["wake_time"] == {"2026-11-28": 510}  # 8:30 AM
