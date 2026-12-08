from datetime import timedelta

import pytest
from conftest import csrf_headers

ROUTE = "/api/v1/feedback"
REACTIVE = "/api/v1/reactive"


@pytest.fixture
def browser(demo):
    return demo, csrf_headers(demo)


def planned(client, headers, **body):
    """A reactive session with a plan ready to review (no clarifying questions)."""
    result = client.post(f"{REACTIVE}/diagnose", headers=headers,
                         json={"n_days": 7, "clarify": False, **body}).json
    assert result["status"] == "plan"
    return result["session_id"], result["plan"]["items"]


def decide(client, headers, session_id, item_id, decision, **extra):
    return client.post(f"{ROUTE}/decision", headers=headers, json={
        "journey": "reactive", "session_id": session_id, "item_id": item_id,
        "decision": decision, **extra,
    })


def test_check_times_reports_fits_conflict_and_flexible(browser):
    client, headers = browser
    # Demo "busy" calendar: tomorrow (2026-12-01) 9–12 and 13–16 UTC.
    reply = client.post(f"{ROUTE}/check", headers=headers, json={"items": [
        {"id": "lunch_walk", "start": "2026-12-01T12:00:00+00:00", "end": "2026-12-01T12:30:00+00:00"},
        {"id": "meeting_walk", "start": "2026-12-01T10:00:00+00:00", "end": "2026-12-01T10:20:00+00:00"},
        {"id": "bedtime", "start": None, "end": None},
    ]}).json
    assert reply["calendar_status"] == "ready"
    status = {r["id"]: r for r in reply["results"]}
    assert status["lunch_walk"]["status"] == "fits"
    assert status["meeting_walk"]["status"] == "conflict"
    assert status["meeting_walk"]["conflicts"][0]["start"].startswith("2026-12-01T09:00")
    assert status["bedtime"]["status"] == "flexible"


def test_unavailable_calendar_means_unknown_not_free(browser):
    client, headers = browser
    reply = client.post(f"{ROUTE}/check", headers=headers, json={
        "calendar_scenario": "denied",
        "items": [{"id": "walk", "start": "2026-12-01T12:00:00+00:00",
                   "end": "2026-12-01T12:30:00+00:00"}],
    }).json
    assert reply["calendar_status"] == "unavailable"
    assert reply["results"][0]["status"] == "unknown"


def test_check_rejects_bad_times(browser):
    client, headers = browser
    for item in (
        {"id": "walk", "start": "2026-12-01T12:00:00+00:00"},  # no end
        {"id": "walk", "start": "2026-12-01T12:00:00", "end": "2026-12-01T12:30:00"},  # no offset
        {"id": "walk", "start": "2026-12-01T12:30:00+00:00", "end": "2026-12-01T12:00:00+00:00"},
    ):
        assert client.post(f"{ROUTE}/check", headers=headers,
                           json={"items": [item]}).status_code == 400


def test_decisions_are_saved_and_summarised(browser):
    client, headers = browser
    session_id, items = planned(client, headers)
    first, second = items[0]["id"], items[1]["id"]
    assert decide(client, headers, session_id, first, "accepted").status_code == 200
    assert decide(client, headers, session_id, second, "rejected",
                  reason_id="other_plans").status_code == 200
    # Changing your mind replaces the earlier answer in the summary.
    decide(client, headers, session_id, first, "rejected", reason_id="too_tired")
    decide(client, headers, session_id, first, "accepted")

    summary = client.get(f"{ROUTE}/summary").json
    assert summary["decisions"] == {"accepted": 1, "rejected": 1}
    assert summary["reject_reasons"] == {"other_plans": 1}
    assert summary["completion_rate"] is None


def test_decision_input_is_checked(browser):
    client, headers = browser
    session_id, items = planned(client, headers)
    item_id = items[0]["id"]
    assert decide(client, headers, session_id, "made_up", "accepted").status_code == 404
    assert decide(client, headers, "no-such-session", item_id, "accepted").status_code == 404
    assert decide(client, headers, session_id, item_id, "accepted",
                  reason_id="commute").status_code == 400  # accepted items have no reason
    assert decide(client, headers, session_id, item_id, "rejected",
                  reason_id="other").status_code == 400  # "other" needs a note
    assert client.post(f"{ROUTE}/decision", json={}).status_code == 403  # no CSRF

    other = client.application.test_client()
    assert decide(other, csrf_headers(other), session_id, item_id,
                  "accepted").status_code == 404  # another student's plan


def test_checkin_after_a_started_plan(browser, clock):
    client, headers = browser
    session_id, items = planned(client, headers)
    ids = [i["id"] for i in items]
    outcomes = [{"item_id": ids[0], "outcome": "done"},
                {"item_id": ids[1], "outcome": "did_not_fit", "note": "Lab ran late"}]

    early = client.post(f"{ROUTE}/outcomes", headers=headers,
                        json={"session_id": session_id, "outcomes": outcomes})
    assert early.status_code == 409  # not started yet

    client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    pending = client.get(f"{ROUTE}/checkins").json["checkins"]
    assert [c["session_id"] for c in pending] == [session_id]
    assert pending[0]["due"] is False

    clock[0] += timedelta(days=3)
    assert client.get(f"{ROUTE}/checkins").json["checkins"][0]["due"] is True

    bad = [{"item_id": ids[0], "outcome": "done"}, {"item_id": ids[0], "outcome": "skipped"}]
    assert client.post(f"{ROUTE}/outcomes", headers=headers,
                       json={"session_id": session_id, "outcomes": bad}).status_code == 400

    saved = client.post(f"{ROUTE}/outcomes", headers=headers,
                        json={"session_id": session_id, "outcomes": outcomes})
    assert saved.json == {"status": "saved", "done": 1, "total": 2}
    assert client.get(f"{ROUTE}/checkins").json["checkins"] == []
    again = client.post(f"{ROUTE}/outcomes", headers=headers,
                        json={"session_id": session_id, "outcomes": outcomes})
    assert again.status_code == 409

    summary = client.get(f"{ROUTE}/summary").json
    assert summary["outcomes"] == {"done": 1, "did_not_fit": 1}
    assert summary["completion_rate"] == 0.5


def test_proactive_items_use_the_same_feedback_flow(browser):
    client, headers = browser
    item = {"id": "stretch", "date": "2026-12-02", "start": "2026-12-02T17:00:00+00:00",
            "end": "2026-12-02T17:15:00+00:00", "title": "Stretch break",
            "rationale": "Long study block before it"}
    body = {"journey": "proactive", "session_id": "pro-1", "item_id": "stretch",
            "decision": "accepted"}
    assert client.post(f"{ROUTE}/decision", headers=headers, json=body).status_code == 400
    assert client.post(f"{ROUTE}/decision", headers=headers,
                       json={**body, "item": item}).status_code == 200
    saved = client.post(f"{ROUTE}/outcomes", headers=headers, json={
        "journey": "proactive", "session_id": "pro-1",
        "outcomes": [{"item_id": "stretch", "outcome": "done"}],
    })
    assert saved.json["done"] == 1
