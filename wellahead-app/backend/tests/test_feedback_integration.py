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


def test_question_catalog_maps_every_barrier_to_com_b(browser):
    client, _ = browser
    catalog = client.get(f"{ROUTE}/questions").json
    assert catalog["opening"].startswith("Plans that meet a real week")
    assert {b["com_b"] for b in catalog["barriers"]} == {"capability", "opportunity", "motivation"}
    assert all(b["question"] and len(b["options"]) >= 2 for b in catalog["barriers"])
    assert [o["id"] for o in catalog["done"]["options"]] == ["keep", "longer", "easier"]


@pytest.mark.parametrize("barrier, answer, technique, expected", [
    ("schedule_clash", "usually", "1.2", "If it's Tuesday at 4:00 PM, then I'll start my 15-minute walk."),
    ("forgot", "finish_lunch", "7.1", "When I finish lunch, I'll start my 15-minute walk."),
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
        checked = client.post(f"{ROUTE}/check", headers=headers, json={"items": [
            {"id": "next", "start": suggestion["start"], "end": suggestion["end"]}]}).json
        assert checked["results"][0]["status"] == "fits"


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
    assert reflect(client, headers, session_id, skipped, "forgot", "get_home").status_code == 409
    session_id, items = checked_in(client, headers)
    assert reflect(client, headers, session_id, skipped, "forgot", "made_up").status_code == 400
    assert reflect(client, headers, session_id, skipped, "done", "keep").status_code == 400
    assert reflect(client, headers, session_id, done, "forgot", "get_home").status_code == 400
    assert reflect(client, headers, session_id, skipped, "forgot", "get_home").status_code == 200
    assert reflect(client, headers, session_id, skipped, "place", "closer").status_code == 409


def test_kept_suggestions_and_barrier_summary(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    first = reflect(client, headers, session_id, items[0]["id"], "forgot", "get_home").json
    second = reflect(client, headers, session_id, items[1]["id"], "done", "keep").json
    decide_url = f"{ROUTE}/suggestions/{{}}/decision"
    assert client.post(decide_url.format(first["reflection_id"]), headers=headers,
                       json={"decision": "kept"}).status_code == 200
    client.post(decide_url.format(second["reflection_id"]), headers=headers,
                json={"decision": "dismissed"})
    assert client.post(decide_url.format("nope"), headers=headers,
                       json={"decision": "kept"}).status_code == 404

    kept = client.get(f"{ROUTE}/kept").json["kept"]
    assert [k["item_id"] for k in kept] == [items[0]["id"]]
    assert kept[0]["suggestion"]["if_then"].startswith("When I get home")

    summary = client.get(f"{ROUTE}/summary").json
    assert summary["barriers"] == {"forgot": 1}
    assert summary["com_b"] == {"capability": 1}
    assert (summary["suggestions_kept"], summary["suggestions_dismissed"]) == (1, 1)


def revise(client, headers, session_id, item_id, reason_id, **extra):
    return client.post(f"{REACTIVE}/revise", headers=headers, json={
        "session_id": session_id, "item_id": item_id, "reason_id": reason_id, **extra,
    })


@pytest.mark.parametrize("prefer, hours", [
    ("morning", (8, 11)), ("afternoon", (14, 17)), ("evening", (17, 20)),
])
def test_doesnt_fit_follow_up_moves_to_the_part_of_day_asked_for(browser, prefer, hours):
    client, headers = browser
    session_id, items = planned(client, headers)
    reply = revise(client, headers, session_id, items[0]["id"], "too_tired", prefer=prefer)
    assert reply.status_code == 200
    item = reply.json["item"]
    assert hours[0] <= int(item["start"][11:13]) < hours[1]
    assert item["rationale"] == f"Moved to the {prefer} after your feedback."
    checked = client.post(f"{ROUTE}/check", headers=headers, json={"items": [
        {"id": "x", "start": item["start"], "end": item["end"]}]}).json
    assert checked["results"][0]["status"] == "fits"
    other = next(i for i in items if i["id"] != items[0]["id"])
    assert item["date"] != other["date"]  # still one activity per day


def test_doesnt_fit_follow_up_another_day(browser):
    client, headers = browser
    session_id, items = planned(client, headers)
    item = revise(client, headers, session_id, items[0]["id"], "commute",
                  prefer="another_day").json["item"]
    assert item["date"] != items[0]["date"]
    assert item["rationale"] == "Moved to another day after your feedback."


def test_doesnt_fit_without_a_preference_still_works_and_bad_values_are_refused(browser):
    client, headers = browser
    session_id, items = planned(client, headers)
    assert revise(client, headers, session_id, items[0]["id"], "too_tired",
                  prefer="midnight").status_code == 400
    assert revise(client, headers, session_id, items[0]["id"], "other_plans").status_code == 200


# ---------------------------------------------------------------- timing preferences

PREFS = f"{ROUTE}/preferences"


@pytest.mark.parametrize("text, expected", [
    ("I don't like to walk during the afternoon", [("afternoon", "avoid")]),
    ("Afternoons are packed with labs", [("afternoon", "avoid")]),
    ("I'd rather go in the morning", [("morning", "prefer")]),
    ("Not in the afternoon, mornings work better", [("afternoon", "avoid"), ("morning", "prefer")]),
    ("Too tired at night but lunch is good", [("evening", "avoid"), ("midday", "prefer")]),
    ("My knee hurts", []),
])
def test_detects_timing_preferences_in_a_typed_reason(browser, text, expected):
    client, headers = browser
    matches = client.post(f"{PREFS}/detect", headers=headers, json={"text": text}).json["matches"]
    assert [(m["window"], m["stance"]) for m in matches] == expected


def test_preferences_are_saved_replaced_and_removed(browser):
    client, headers = browser
    save = {"window": "afternoon", "stance": "avoid", "note": "I don't like walking then"}
    assert client.post(PREFS, headers=headers, json=save).json["label"] == "Avoid afternoons"
    client.post(PREFS, headers=headers, json={"window": "morning", "stance": "prefer"})
    client.post(PREFS, headers=headers, json={**save, "stance": "prefer"})  # replaces
    saved = client.get(PREFS).json["preferences"]
    assert {(p["window"], p["stance"]) for p in saved} == {("morning", "prefer"),
                                                          ("afternoon", "prefer")}
    assert client.delete(f"{PREFS}/afternoon", headers=headers).status_code == 200
    assert client.delete(f"{PREFS}/afternoon", headers=headers).status_code == 404
    assert client.post(PREFS, headers=headers,
                       json={"window": "night", "stance": "avoid"}).status_code == 400


def test_saved_avoid_keeps_new_plans_out_of_that_part_of_the_day(browser):
    client, headers = browser
    _, items = planned(client, headers)
    assert any(11 <= int(i["start"][11:13]) < 14 for i in items)  # demo walks land at midday

    client.post(PREFS, headers=headers, json={"window": "midday", "stance": "avoid"})
    _, items = planned(client, headers)
    timed = [i for i in items if i["start"]]
    assert timed and not any(11 <= int(i["start"][11:13]) < 14 for i in timed)


def test_something_else_reason_with_one_time_avoid(browser):
    client, headers = browser
    session_id, items = planned(client, headers)
    reply = revise(client, headers, session_id, items[0]["id"], "other", avoid=["midday"])
    item = reply.json["item"]
    assert reply.status_code == 200 and item["start"]
    assert not 11 <= int(item["start"][11:13]) < 14
    assert client.get(PREFS).json["preferences"] == []  # nothing saved for "just this time"
    decision = decide(client, headers, session_id, items[1]["id"], "rejected", reason_id="other",
                      note="I don't like walking at lunch")
    assert decision.status_code == 200


def test_check_in_suggestions_respect_saved_preferences(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    for window in ("midday", "afternoon", "evening"):
        client.post(PREFS, headers=headers, json={"window": window, "stance": "avoid"})
    suggestion = reflect(client, headers, session_id, items[0]["id"], "schedule_clash",
                         "one_off").json["suggestion"]
    assert 8 <= int(suggestion["start"][11:13]) < 11  # only mornings are left
