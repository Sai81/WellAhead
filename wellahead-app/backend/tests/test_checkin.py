"""After-plan check-in: "How did the previous plan go?", then a behaviour-change follow-up."""

from datetime import date, datetime, timedelta

import pytest
from conftest import csrf_headers

ROUTE = "/api/v1/feedback"
REACTIVE = "/api/v1/reactive"


@pytest.fixture
def browser(demo):
    return demo, csrf_headers(demo)


def busy_on(client, day: str) -> list[dict]:
    """The demo calendar's busy periods for one day (fails loudly if it can't be read)."""
    after = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    reply = client.get(f"/api/v1/calendar/busy?start_date={day}&end_date={after}&timezone=UTC").json
    assert reply["status"] == "ready", reply
    return reply["busy"]


def planned(client, headers, **body):
    """A reactive session with a plan ready to review (no clarifying questions)."""
    result = client.post(f"{REACTIVE}/diagnose", headers=headers,
                         json={"n_days": 7, "clarify": False, **body}).json
    assert result["status"] == "plan"
    return result["session_id"], result["plan"]["items"]


def checked_in(client, headers):
    """A started plan with walk_1 skipped and walk_2 done."""
    session_id, items = planned(client, headers)
    client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    client.post(f"{ROUTE}/outcomes", headers=headers, json={"session_id": session_id, "outcomes": [
        {"item_id": items[0]["id"], "outcome": "skipped"},
        {"item_id": items[1]["id"], "outcome": "done"},
    ]})
    return session_id, items


def reflect(client, headers, session_id, item_id, barrier, answer, **extra):
    return client.post(f"{ROUTE}/reflect", headers=headers, json={
        "session_id": session_id, "item_id": item_id, "barrier": barrier, "answer": answer, **extra,
    })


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
    assert saved.json == {"status": "saved", "done": 1, "total": 2, "learned": []}
    assert client.get(f"{ROUTE}/checkins").json["checkins"] == []
    again = client.post(f"{ROUTE}/outcomes", headers=headers,
                        json={"session_id": session_id, "outcomes": outcomes})
    assert again.status_code == 409


def test_question_catalog_maps_every_barrier_to_com_b(browser):
    client, _ = browser
    catalog = client.get(f"{ROUTE}/questions").json
    assert catalog["opening"].startswith("Plans that meet a real week")
    assert {b["com_b"] for b in catalog["barriers"]} == {"capability", "opportunity", "motivation"}
    assert all(b["question"] and len(b["options"]) >= 2 for b in catalog["barriers"])
    assert [o["id"] for o in catalog["done"]["options"]] == ["keep", "longer", "easier"]


@pytest.mark.parametrize("barrier, answer, technique, expected", [
    ("schedule_clash", "daily", "1.2", "then I'll start my 15-minute walk."),
    ("low_energy", "one_off", "8.7", "then I'll start my 10-minute walk."),
    ("place", "indoors", "12.1", "then I'll start my indoor 15-minute walk."),
    ("low_motivation", "with_someone", "3.1", "15-minute walk with a friend."),
])
def test_each_barrier_gets_a_tailored_if_then_plan(browser, barrier, answer, technique, expected):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    reply = reflect(client, headers, session_id, items[0]["id"], barrier, answer).json
    assert reply["technique"]["code"] == technique
    assert reply["com_b"] in {"capability", "opportunity", "motivation"}
    assert reply["message"]  # a non-judgemental reflection
    suggestion = reply["suggestion"]
    assert expected in suggestion["if_then"]
    assert suggestion["backup"]  # a coping plan for the same barrier
    if suggestion["start"]:
        assert suggestion["fit"] == "fits"
        start = datetime.fromisoformat(suggestion["start"])
        end = datetime.fromisoformat(suggestion["end"])
        assert not any(start < datetime.fromisoformat(b["end"])
                       and datetime.fromisoformat(b["start"]) < end
                       for b in busy_on(client, suggestion["start"][:10]))


def test_most_days_moves_to_another_part_of_the_day(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    suggestion = reflect(client, headers, session_id, items[0]["id"], "schedule_clash",
                         "daily").json["suggestion"]
    assert not 11 <= int(suggestion["start"][11:13]) < 14  # the original 1pm walk was midday


def test_not_a_priority_is_respected(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    reply = reflect(client, headers, session_id, items[0]["id"], "low_motivation",
                    "not_priority").json
    assert reply["suggestion"] is None and reply["technique"] is None
    assert "priorities" in reply["message"]


def test_done_items_can_grow_and_unknown_calendar_is_flagged(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    reply = reflect(client, headers, session_id, items[1]["id"], "done", "longer",
                    calendar_scenario="denied").json
    assert reply["suggestion"]["title"] == "20-minute walk"
    assert reply["suggestion"]["fit"] == "unknown"  # never claim it fits an unread calendar


def test_reflect_input_is_checked(browser):
    client, headers = browser
    session_id, items = planned(client, headers)
    skipped, done = items[0]["id"], items[1]["id"]
    assert reflect(client, headers, session_id, skipped, "low_energy", "weekday").status_code == 409
    session_id, items = checked_in(client, headers)
    assert reflect(client, headers, session_id, skipped, "low_energy", "made_up").status_code == 400
    assert reflect(client, headers, session_id, skipped, "done", "keep").status_code == 400
    assert reflect(client, headers, session_id, done, "low_energy", "weekday").status_code == 400
    assert reflect(client, headers, session_id, skipped, "low_energy", "weekday").status_code == 200
    assert reflect(client, headers, session_id, skipped, "place", "closer").status_code == 409


def test_suggestions_are_kept_or_dismissed(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    first = reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "one_off").json
    second = reflect(client, headers, session_id, items[1]["id"], "done", "keep").json
    decide_url = f"{ROUTE}/suggestions/{{}}/decision"
    assert client.post(decide_url.format(first["reflection_id"]), headers=headers,
                       json={"decision": "kept"}).status_code == 200
    client.post(decide_url.format(second["reflection_id"]), headers=headers,
                json={"decision": "dismissed"})
    assert client.post(decide_url.format("nope"), headers=headers,
                       json={"decision": "kept"}).status_code == 404




def test_the_forgot_option_is_gone_for_now(browser):
    client, _ = browser
    ids = [b["id"] for b in client.get(f"{ROUTE}/questions").json["barriers"]]
    assert "forgot" not in ids


# ---------------------------------------------------------------- learning preferences


def walk_day(items) -> str:
    return datetime.fromisoformat(items[0]["start"]).strftime("%A")


def test_how_often_is_asked_for_timing_reasons(browser):
    client, _ = browser
    barriers = {b["id"]: b for b in client.get(f"{ROUTE}/questions").json["barriers"]}
    for key in ("schedule_clash", "low_energy"):
        assert barriers[key]["question"] == "Does that come up a lot?"
        assert [o["label"] for o in barriers[key]["options"]] == [
            "Just this time", "Most {weekday}s", "Most days"]


def test_just_this_time_saves_nothing(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    reply = reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "one_off").json
    assert reply["saved_preferences"] == []
    assert client.get(f"{ROUTE}/preferences").json["preferences"] == []


def test_most_weekdays_saves_prefer_not_for_that_activity_and_day(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    day = walk_day(items)
    reply = reflect(client, headers, session_id, items[0]["id"], "low_energy", "weekday").json
    assert [p["label"] for p in reply["saved_preferences"]] == [
        f"Prefer not {day}s at midday for walks"]  # the 1pm walk was midday
    saved = client.get(f"{ROUTE}/preferences").json["preferences"]
    assert [(p["activity"], p["window"], p["days"], p["stance"]) for p in saved] == [
        ("walk", "midday", day.lower(), "prefer_not")]


def test_most_days_saves_every_day_and_warns_about_a_change(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    client.post(f"{ROUTE}/preferences", headers=headers, json={
        "title": "Evening walk", "window": "midday", "days": "every", "stance": "prefer"})
    pending_warning = client.post(f"{ROUTE}/preferences/conflict", headers=headers, json={
        "title": items[0]["title"], "window": "midday", "days": "every", "stance": "prefer_not"}).json
    assert pending_warning == {"replaces": "Prefer midday for walks"}
    reply = reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "daily").json
    assert reply["saved_preferences"][0]["label"] == "Prefer not midday for walks"
    assert reply["saved_preferences"][0]["replaces"] == "Prefer midday for walks"
    body = client.get(f"{ROUTE}/preferences").json
    assert [p["label"] for p in body["preferences"]] == ["Prefer not midday for walks"]
    assert [(p["label"], p["replaced_by"]) for p in body["previous"]] == [
        ("Prefer midday for walks", "Prefer not midday for walks")]


def test_checkins_carry_the_warning_before_saving(browser):
    client, headers = browser
    session_id, items = planned(client, headers)
    client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    client.post(f"{ROUTE}/preferences", headers=headers, json={
        "title": "walk", "window": "midday", "days": "every", "stance": "prefer"})
    item = client.get(f"{ROUTE}/checkins").json["checkins"][0]["items"][0]
    assert item["timing"]["window"] == "midday"
    assert item["timing"]["conflicts"] == {"weekday": None, "daily": "Prefer midday for walks"}


def test_a_repeat_answer_saves_nothing_new(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    assert reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "daily").status_code == 200
    assert reflect(client, headers, session_id, items[0]["id"], "low_energy", "weekday").status_code == 409
    assert len(client.get(f"{ROUTE}/preferences").json["preferences"]) == 1
