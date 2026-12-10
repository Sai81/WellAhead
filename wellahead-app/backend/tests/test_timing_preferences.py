"""Saved timing preferences: offered while fixing a plan, then used for every new plan."""

import pytest
from conftest import csrf_headers

ROUTE = "/api/v1/feedback"
REACTIVE = "/api/v1/reactive"


@pytest.fixture
def browser(demo):
    return demo, csrf_headers(demo)


def planned(client, headers, **body):
    result = client.post(f"{REACTIVE}/diagnose", headers=headers,
                         json={"n_days": 7, "clarify": False, **body}).json
    assert result["status"] == "plan"
    return result["session_id"], result["plan"]["items"]


def checked_in(client, headers):
    session_id, items = planned(client, headers)
    client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    client.post(f"{ROUTE}/outcomes", headers=headers, json={"session_id": session_id, "outcomes": [
        {"item_id": items[0]["id"], "outcome": "skipped"},
        {"item_id": items[1]["id"], "outcome": "done"},
    ]})
    return session_id, items


def reflect(client, headers, session_id, item_id, barrier, answer):
    return client.post(f"{ROUTE}/reflect", headers=headers, json={
        "session_id": session_id, "item_id": item_id, "barrier": barrier, "answer": answer})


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


def test_check_in_suggestions_respect_saved_preferences(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    for window in ("midday", "afternoon", "evening"):
        client.post(PREFS, headers=headers, json={"window": window, "stance": "avoid"})
    suggestion = reflect(client, headers, session_id, items[0]["id"], "schedule_clash",
                         "one_off").json["suggestion"]
    assert 8 <= int(suggestion["start"][11:13]) < 11  # only mornings are left


def test_saved_avoid_keeps_look_ahead_plans_out_of_that_part_of_the_day(browser):
    client, headers = browser
    client.post(PREFS, headers=headers, json={"window": "midday", "stance": "avoid"})
    plan = client.post("/api/v1/proactive/look-ahead", headers=headers,
                       json={"n_days": 7, "collect_feedback": False}).json
    timed = [i for i in plan["plan"]["items"] if i["start"]]
    assert not any(11 <= int(i["start"][11:13]) < 14 for i in timed)


# ---------------------------------------------------------------- preferred times


def test_prefer_mornings_puts_new_back_on_track_walks_in_the_morning(browser):
    client, headers = browser
    _, before = planned(client, headers)
    client.post(PREFS, headers=headers, json={"window": "morning", "stance": "prefer"})
    _, after = planned(client, headers)
    # Today's morning has passed, so only later days can move.
    later = [i for i in after if i["start"] and i["date"] > "2026-11-30"]
    assert later and all(8 <= int(i["start"][11:13]) < 11 for i in later)
    assert [i["start"] for i in after] != [i["start"] for i in before]


def test_a_preference_never_removes_a_day():
    from app import feedback_prefs
    gaps = [{"start": "2026-12-01T13:00:00+00:00", "end": "2026-12-01T16:00:00+00:00"},
            {"start": "2026-12-02T08:00:00+00:00", "end": "2026-12-02T12:00:00+00:00"}]
    kept = feedback_prefs.prefer_windows(gaps, {"morning"}, "UTC")
    assert kept == [gaps[0], {"start": "2026-12-02T08:00:00+00:00",
                              "end": "2026-12-02T11:00:00+00:00"}]


def test_both_planning_prompts_include_saved_preferences():
    from app import proactive_agent, reactive_agent
    saved = [{"window": "afternoon", "stance": "avoid", "label": "Avoid afternoons"}]
    reactive_context = {k: [] for k in ("comparisons", "flagged", "answers",
                                        "upcoming_calendar", "free_gaps")}
    reactive_context.update(today="2026-11-30", timezone="UTC", plan_window={},
                            preferences=saved)
    prompt = reactive_agent.second_prompt(reactive_context)
    assert "Avoid afternoons" in prompt and "saved timing preferences" in prompt
    proactive_context = {k: [] for k in ("baselines", "anticipations", "feedback",
                                         "planning_for", "upcoming_calendar", "free_gaps",
                                         "day_load")}
    proactive_context.update(today="2026-11-30", timezone="UTC", window={}, preferences=saved)
    prompt = proactive_agent.second_prompt(proactive_context)
    assert "Avoid afternoons" in prompt and "saved timing preferences" in prompt


def test_a_changed_preference_keeps_the_old_one_as_previous(browser):
    client, headers = browser
    route = "/api/v1/feedback/preferences"
    client.post(route, headers=headers, json={"window": "afternoon", "stance": "avoid"})
    client.post(route, headers=headers, json={"window": "afternoon", "stance": "avoid"})  # same: no history
    client.post(route, headers=headers, json={"window": "afternoon", "stance": "prefer"})
    body = client.get(route).json
    assert [p["label"] for p in body["preferences"]] == ["Prefer afternoons"]  # the current one
    assert [(p["label"], p["replaced_by"]) for p in body["previous"]] == [
        ("Avoid afternoons", "Prefer afternoons")]

    client.delete(f"{route}/afternoon", headers=headers)
    body = client.get(route).json
    assert body["preferences"] == []
    assert [(p["label"], p["replaced_by"]) for p in body["previous"]] == [
        ("Prefer afternoons", None), ("Avoid afternoons", "Prefer afternoons")]
