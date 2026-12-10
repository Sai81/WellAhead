"""After-plan check-in: "How did your plan go?", then a behaviour-change follow-up."""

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
    assert saved.json == {"status": "saved", "done": 1, "total": 2}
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
    ("schedule_clash", "usually", "1.2", "If it's Tuesday at 4:00 PM, then I'll start my 15-minute walk."),
    ("low_energy", "morning", "8.7", "If it's Tuesday at 8:00 AM, then I'll start my 10-minute walk."),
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


def test_usually_busy_moves_to_another_part_of_the_day(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    suggestion = reflect(client, headers, session_id, items[0]["id"], "schedule_clash",
                         "usually").json["suggestion"]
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
    assert reflect(client, headers, session_id, skipped, "low_energy", "evening").status_code == 409
    session_id, items = checked_in(client, headers)
    assert reflect(client, headers, session_id, skipped, "low_energy", "made_up").status_code == 400
    assert reflect(client, headers, session_id, skipped, "done", "keep").status_code == 400
    assert reflect(client, headers, session_id, done, "low_energy", "evening").status_code == 400
    assert reflect(client, headers, session_id, skipped, "low_energy", "evening").status_code == 200
    assert reflect(client, headers, session_id, skipped, "place", "closer").status_code == 409


def test_suggestions_are_kept_or_dismissed(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    first = reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "usually").json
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


def checked_in_with_note(client, headers, note):
    session_id, items = planned(client, headers)
    client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    client.post(f"{ROUTE}/outcomes", headers=headers, json={"session_id": session_id, "outcomes": [
        {"item_id": items[0]["id"], "outcome": "did_not_fit", "note": note},
        {"item_id": items[1]["id"], "outcome": "done"},
    ]})
    return session_id, items


def test_usually_taken_offers_to_avoid_that_part_of_the_day(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    reply = reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "usually").json
    assert reply["suggested_preferences"] == [
        {"window": "midday", "stance": "avoid", "label": "Avoid midday", "replaces": None}]  # 1pm walk


def test_too_tired_offers_to_move_to_the_time_with_more_energy(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    reply = reflect(client, headers, session_id, items[0]["id"], "low_energy", "morning").json
    assert [p["label"] for p in reply["suggested_preferences"]] == [
        "Avoid midday", "Prefer mornings"]  # tired at the 1pm walk, more energy in the morning


def test_a_change_says_what_it_replaces(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    client.post(f"{ROUTE}/preferences", headers=headers,
                json={"window": "midday", "stance": "prefer"})
    reply = reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "usually").json
    assert reply["suggested_preferences"] == [
        {"window": "midday", "stance": "avoid", "label": "Avoid midday", "replaces": "Prefer midday"}]


def test_a_note_about_timing_is_learned_too(browser):
    client, headers = browser
    session_id, items = checked_in_with_note(client, headers, "evenings never work for me")
    reply = reflect(client, headers, session_id, items[0]["id"], "schedule_clash",
                    "one_off").json
    assert [p["label"] for p in reply["suggested_preferences"]] == ["Avoid evenings"]


def test_nothing_is_offered_twice(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    client.post(f"{ROUTE}/preferences", headers=headers,
                json={"window": "midday", "stance": "avoid"})  # the walk's own part of the day
    reply = reflect(client, headers, session_id, items[0]["id"], "schedule_clash", "usually").json
    assert reply["suggested_preferences"] == []
