"""Mocked Google v4 contracts; these checks do not demonstrate account access."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.google_health import GoogleHealthProvider
from app.normalization import normalize_sleep, normalize_steps
from app.provider import ACTIVITY_SCOPE, SLEEP_SCOPE, SOURCE_FAMILY, ProviderError

START, END = date(2026, 10, 30), date(2026, 11, 1)
TOKEN = {"access_token": "fictional", "scope": f"{ACTIVITY_SCOPE} {SLEEP_SCOPE}"}
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "provider"


def wire(name):
    return json.loads((FIXTURES / name).read_text())


def sleep_point(name="sleep-1", asleep="420", end="2026-10-31T23:30:00Z", offset="3600s"):
    summary = {} if asleep is None else {"minutesAsleep": asleep}
    return {
        "dataPointName": name,
        "sleep": {
            "interval": {
                "startTime": "2026-10-31T15:00:00Z",
                "startUtcOffset": "3600s",
                "endTime": end,
                "endUtcOffset": offset,
            },
            "metadata": {"mainSleep": True, "processed": True},
            "summary": summary,
        },
    }


def test_rollup_zero_missing_and_absent_day_are_distinct():
    points = [
        {
            "civilStartTime": {"date": {"year": 2026, "month": 10, "day": 30}},
            "steps": {"countSum": "0"},
        }
    ]
    records = normalize_steps(points, START, END)
    assert [r["value"] for r in records] == [0, None]
    assert [r["status"] for r in records] == ["observed", "missing"]


@pytest.mark.parametrize("count", ["-1", "1.5", "NaN", True, "infinity"])
def test_bad_step_values_fail_closed(count):
    with pytest.raises(ProviderError, match="unsupported"):
        normalize_steps(
            [
                {
                    "civilStartTime": {"date": {"year": 2026, "month": 10, "day": 30}},
                    "steps": {"countSum": count},
                }
            ],
            START,
            END,
        )


def test_sleep_uses_provider_wake_offset_and_missing_asleep_stays_null():
    record = normalize_sleep(sleep_point(asleep=None))
    assert record["wake_date"] == "2026-11-01"
    assert record["minutes_asleep"] is None
    assert record["status"] == "missing"
    record = normalize_sleep(sleep_point(asleep="0"))
    assert record["minutes_asleep"] == 0


async def test_step_request_uses_closed_open_civil_days_and_family():
    async def handle(request):
        assert request.url.path.endswith("/steps/dataPoints:dailyRollUp")
        body = json.loads(request.content)
        assert body == {
            "range": {
                "start": {"date": {"year": 2026, "month": 10, "day": 30}, "time": {}},
                "end": {"date": {"year": 2026, "month": 11, "day": 1}, "time": {}},
            },
            "windowSizeDays": 1,
            "dataSourceFamily": SOURCE_FAMILY,
        }
        return httpx.Response(200, json=wire("steps_daily_rollup.json"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        records = await GoogleHealthProvider(TOKEN, client=client).get_daily_steps(None, START, END)
    assert [r["value"] for r in records] == [0, None]


async def test_sleep_all_pages_staged_and_filter_is_wake_date():
    requests = []

    async def handle(request):
        requests.append(request)
        assert request.url.params["pageSize"] == "25"
        assert (
            request.url.params["filter"]
            == 'sleep.interval.civil_end_time >= "2026-10-30" AND sleep.interval.civil_end_time < "2026-11-02"'
        )
        if len(requests) == 1:
            return httpx.Response(200, json=wire("sleep_reconcile_page_1.json"))
        assert request.url.params["pageToken"] == "synthetic-page-2"
        return httpx.Response(200, json=wire("sleep_reconcile_page_2.json"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        records = await GoogleHealthProvider(TOKEN, client=client).get_sleep_sessions(
            None, START, date(2026, 11, 2)
        )
    assert len(requests) == len(records) == 2
    assert records[0]["minutes_asleep"] == 420
    assert records[0]["wake_date"] == "2026-10-31"
    assert records[1]["status"] == "processing"
    assert records[1]["minutes_asleep"] is None


async def test_failed_second_sleep_page_never_returns_partial_window():
    count = 0

    async def handle(request):
        nonlocal count
        count += 1
        return (
            httpx.Response(200, json={"dataPoints": [sleep_point()], "nextPageToken": "second"})
            if count == 1
            else httpx.Response(403, json={"error": {}})
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ProviderError) as error:
            await GoogleHealthProvider(TOKEN, client=client).get_sleep_sessions(
                None, START, date(2026, 11, 2)
            )
    assert error.value.code == "MISSING_SCOPE"


async def test_unlinked_account_and_missing_scopes_are_not_connected():
    async def handle(request):
        return httpx.Response(
            400,
            json={
                "error": {
                    "status": "FAILED_PRECONDITION",
                    "details": [{"reason": "ACCOUNT_NOT_LINKED"}],
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await GoogleHealthProvider(TOKEN, client=client).verify_identity()
        assert result["status"] == "account_not_linked" and not result["capabilities"]
        result = await GoogleHealthProvider({"scope": "openid"}, client=client).verify_identity()
        assert result["status"] == "partial_permissions" and not result["capabilities"]


async def test_expired_token_refreshed_once_then_requires_reconnection():
    calls, refreshes = [], []

    async def handle(request):
        calls.append(request.headers["Authorization"])
        return httpx.Response(401, json={})

    async def refresh():
        refreshes.append(True)
        return {"access_token": "fictional-new"}

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ProviderError) as error:
            await GoogleHealthProvider(TOKEN, client=client, refresh=refresh).verify_identity()
    assert error.value.code == "RECONNECT_REQUIRED"
    assert calls == ["Bearer fictional", "Bearer fictional-new"] and len(refreshes) == 1


async def test_transient_retries_honor_retry_after():
    calls, pauses = [], []

    async def handle(request):
        calls.append(True)
        return (
            httpx.Response(429, headers={"Retry-After": "0.25"}, json={})
            if len(calls) < 3
            else httpx.Response(200, json={"healthUserId": "fictional-id"})
        )

    async def pause(seconds):
        pauses.append(seconds)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await GoogleHealthProvider(TOKEN, client=client, sleep=pause).verify_identity()
    assert result["status"] == "connected"
    assert len(calls) == 3 and pauses == [0.25, 0.25]
