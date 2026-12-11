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
from app.provider import ACTIVITY_SCOPE, CALENDAR_SCOPE, HEART_RATE_SCOPE, SLEEP_SCOPE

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
        "heart_rate": False,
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
        if request.url.path.endswith("exercise/dataPoints:reconcile"):
            return httpx.Response(200, json={})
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
        "resting_hr": None, "workout_minutes": None, "calories_out": None,
    }
    # This mock answers every daily roll-up with steps, so Active Zone Minutes and calories fail
    # on their own while steps and sleep still save.
    assert first["context_streams"]["active_zone_minutes"]["error_code"] == "invalid_provider_data"
    assert first["context_streams"]["calories_out"]["error_code"] == "invalid_provider_data"
    # Heart rate is optional and this account left it unticked: reported, and never requested.
    assert first["context_streams"]["resting_hr"]["error_code"] == "missing_scope"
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


def _google_day(date):
    year, month, day = map(int, date.split("-"))
    return {"year": year, "month": month, "day": day}


def _steps(**by_day):
    return {"rollupDataPoints": [
        {"civilStartTime": {"date": _google_day(day)}, "steps": {"countSum": str(count)}}
        for day, count in by_day.items()
    ]}


def _workout(start, end, offset="-18000s", **extra):
    return {"exercise": {"interval": {
        "startTime": start, "endTime": end, "startUtcOffset": offset, "endUtcOffset": offset,
    }, **extra}}


class FakeGoogle:
    """Answers by the end of the URL, and keeps what it was asked."""

    token = None

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def request(self, method, url, **kwargs):
        self.asked.append((method, url, kwargs))
        for suffix, answer in self.answers.items():
            if url.endswith(suffix):
                return answer(kwargs) if callable(answer) else answer
        raise AssertionError(url)


STEPS = "dataTypes/steps/dataPoints:dailyRollUp"
WORKOUTS = "dataTypes/exercise/dataPoints:reconcile"
CALORIES = "dataTypes/total-calories/dataPoints:dailyRollUp"
RESTING_HR = "dataTypes/daily-resting-heart-rate/dataPoints:reconcile"


def _window(start, end):
    from app.contracts import DateRange

    return DateRange(start_date=start, end_date=end)


def test_workouts_add_up_by_local_day_and_rest_days_are_zero_only_when_worn():
    from app.google_health import get_workout_minutes

    pages = {
        None: {"nextPageToken": "more", "dataPoints": [
            # 11:30 PM on the 27th in New York, so it belongs to the 27th although it's the 28th
            # in UTC. Two pauses leave 25 active minutes of 40.
            _workout("2026-11-28T04:30:00Z", "2026-11-28T05:10:00Z", activeDuration="1500s"),
        ]},
        "more": {"dataPoints": [
            _workout("2026-11-27T15:00:00Z", "2026-11-27T15:20:00Z", activeDuration="1200.5s"),
            # No active duration given: start to end.
            _workout("2026-11-29T15:00:00Z", "2026-11-29T15:30:00Z"),
        ]},
    }
    google = FakeGoogle({
        STEPS: _steps(**{"2026-11-27": 9000, "2026-11-28": 4000, "2026-11-30": 0}),
        WORKOUTS: lambda kwargs: pages[kwargs["params"].get("pageToken")],
    })
    # The 28th was worn without a workout, so it's a real zero. The 30th counted no steps and
    # the 1st has no record, so neither says anything.
    assert get_workout_minutes(google, _window("2026-11-27", "2026-12-02")) == {
        "2026-11-27": 45, "2026-11-28": 0, "2026-11-29": 30,
    }
    asked = next(kwargs["params"] for _, url, kwargs in google.asked if url.endswith(WORKOUTS))
    assert asked["filter"] == (
        'exercise.interval.civil_start_time >= "2026-11-27" '
        'AND exercise.interval.civil_start_time < "2026-12-02"'
    )


@pytest.mark.parametrize("workout", [
    {},
    {"exercise": {"interval": {"startTime": "2026-11-27T15:00:00Z"}}},
    _workout("2026-11-27T15:00:00Z", "2026-11-27T14:00:00Z"),
    _workout("2026-11-27T15:00:00Z", "2026-11-27T16:00:00Z", activeDuration="long"),
    _workout("2026-11-20T15:00:00Z", "2026-11-20T16:00:00Z"),
])
def test_a_workout_google_describes_oddly_is_refused(workout):
    from app.google_health import get_workout_minutes
    from app.provider import ProviderError

    google = FakeGoogle({STEPS: _steps(), WORKOUTS: {"dataPoints": [workout]}})
    with pytest.raises(ProviderError) as refused:
        get_workout_minutes(google, _window("2026-11-27", "2026-11-30"))
    assert refused.value.code == "INVALID_PROVIDER_DATA"


def test_calories_come_in_14_day_pieces_and_only_for_days_the_watch_was_worn():
    from app.google_health import get_calories_out

    def calories(kwargs):
        assert kwargs["json"]["windowSizeDays"] == 1
        first = kwargs["json"]["range"]["start"]["date"]
        return {"rollupDataPoints": [
            {"civilStartTime": {"date": first}, "totalCalories": {"kcalSum": 2143.6}},
            {"civilStartTime": {"date": {**first, "day": first["day"] + 1}},
             "totalCalories": {"kcalSum": 1650.2}},
        ]}

    google = FakeGoogle({
        STEPS: _steps(**{"2026-11-19": 8000, "2026-12-03": 5000, "2026-12-04": 200}),
        CALORIES: calories,
    })
    # Google estimates resting calories for the 20th too, but the watch was off.
    assert get_calories_out(google, _window("2026-11-19", "2026-12-10")) == {
        "2026-11-19": 2144, "2026-12-03": 2144, "2026-12-04": 1650,
    }
    ranges = [
        (kwargs["json"]["range"]["start"]["date"], kwargs["json"]["range"]["end"]["date"])
        for _, url, kwargs in google.asked if url.endswith(CALORIES)
    ]
    assert ranges == [
        (_google_day("2026-11-19"), _google_day("2026-12-03")),
        (_google_day("2026-12-03"), _google_day("2026-12-10")),
    ]


def test_resting_heart_rate_is_read_by_day():
    from app.google_health import get_resting_hr

    google = FakeGoogle({RESTING_HR: {"dataPoints": [
        {"dailyRestingHeartRate": {"date": _google_day("2026-11-27"), "beatsPerMinute": "57"}},
    ]}})
    assert get_resting_hr(google, _window("2026-11-27", "2026-11-30")) == {"2026-11-27": 57}
    assert google.asked[0][2]["params"]["filter"] == (
        'daily_resting_heart_rate.date >= "2026-11-27" '
        'AND daily_resting_heart_rate.date < "2026-11-30"'
    )


@pytest.mark.parametrize("heart_rate_allowed", [False, True])
def test_a_refresh_fills_in_workouts_calories_and_resting_heart_rate(
    live_factory, heart_rate_allowed
):
    paths, token_scopes = [], []

    def google(request):
        if str(request.url) == TOKEN_URL:
            token_scopes.append(parse_qs(request.content.decode()).get("scope"))
            return httpx.Response(200, json={"access_token": "renewed", "expires_in": 3600})
        path = request.url.path
        paths.append(path)
        day = {"date": _google_day("2026-11-27")}
        answers = {
            "/identity": {"healthUserId": "fixture"},
            STEPS: _steps(**{"2026-11-27": 6000, "2026-11-28": 3000}),
            WORKOUTS: {"dataPoints": [_workout(
                "2026-11-27T15:00:00Z", "2026-11-27T15:45:00Z", activeDuration="2400s"
            )]},
            CALORIES: {"rollupDataPoints": [
                {"civilStartTime": day, "totalCalories": {"kcalSum": 1999.5}}
            ]},
            RESTING_HR: {"dataPoints": [
                {"dailyRestingHeartRate": {**day, "beatsPerMinute": "61"}}
            ]},
        }
        answer = next((a for suffix, a in answers.items() if path.endswith(suffix)), {})
        return httpx.Response(200, json=answer)

    app = live_factory(google)
    browser = app.test_client()
    scopes = [ACTIVITY_SCOPE, SLEEP_SCOPE, CALENDAR_SCOPE]
    if heart_rate_allowed:
        scopes.append(HEART_RATE_SCOPE)
    connect_fixture(app, browser, scopes)
    assert browser.get("/api/v1/session").json["capabilities"]["heart_rate"] is heart_rate_allowed
    result = browser.post(
        "/api/v1/health/refresh", json=RANGE, headers=csrf_headers(browser)
    ).json
    first, second = result["days"][:2]
    assert (first["workout_minutes"], first["calories_out"]) == (40, 2000)
    assert (second["workout_minutes"], second["calories_out"]) == (0, None)
    streams = result["context_streams"]
    assert streams["workout_minutes"]["status"] == streams["calories_out"]["status"] == "ready"
    # An account that never allowed heart rate isn't asked for it, and loses nothing else.
    assert first["resting_hr"] == (61 if heart_rate_allowed else None)
    assert streams["resting_hr"]["error_code"] == (None if heart_rate_allowed else "missing_scope")
    assert any(path.endswith(RESTING_HR) for path in paths) is heart_rate_allowed
    # Google Health rejects Calendar's permission, so its token asks for the health ones alone.
    health_only = {*scopes} - {CALENDAR_SCOPE}
    assert [set(scope[0].split()) for scope in token_scopes] == [health_only]
