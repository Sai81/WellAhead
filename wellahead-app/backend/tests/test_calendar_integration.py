import json

import httpx
from conftest import connect_fixture

from app.provider import ACTIVITY_SCOPE, CALENDAR_SCOPE


def test_calendar_merges_and_clips_busy_time_across_dst_and_distinguishes_denial(live_factory):
    busy = [
        {"start": "2026-10-31T23:00:00-04:00", "end": "2026-11-01T01:30:00-04:00"},
        {"start": "2026-11-01T01:15:00-04:00", "end": "2026-11-01T01:15:00-05:00"},
    ]
    answer = {"busy": busy}

    def google(request):
        assert request.url.path == "/calendar/v3/freeBusy"
        assert json.loads(request.content) == {
            "items": [{"id": "primary"}],
            "timeMin": "2026-11-01T00:00:00-04:00",
            "timeMax": "2026-11-02T00:00:00-05:00",
            "timeZone": "America/New_York",
        }
        return httpx.Response(200, json={"calendars": {"fictional-primary": answer}})

    app = live_factory(google)
    browser = app.test_client()
    connect_fixture(app, browser, [ACTIVITY_SCOPE, CALENDAR_SCOPE])
    route = "/api/v1/calendar/busy"
    query = {"start_date": "2026-11-01", "end_date": "2026-11-02", "timezone": "America/New_York"}
    result = browser.get(route, query_string=query).json
    assert result["status"] == "ready" and result["fetched_at"]
    assert result["busy"] == [
        {"start": "2026-11-01T00:00:00-04:00", "end": "2026-11-01T01:15:00-05:00"},
    ]
    answer["busy"] = []
    assert browser.get(route, query_string=query).json["busy"] == []
    answer["errors"] = [{"reason": "forbidden"}]
    denied = browser.get(route, query_string=query).json
    assert denied["status"] == "unavailable" and denied["busy"] is None
    assert browser.get("/api/v1/session").json["capabilities"]["steps"] is True
    assert (
        browser.get(
            "/api/v1/health/days",
            query_string={
                "start_date": "2026-11-01",
                "end_date": "2026-11-02",
            },
        ).status_code
        == 200
    )
