"""Timing preferences per activity: how they are saved, learned and used in new plans."""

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


def test_activity_comes_from_the_item_title():
    from app.feedback_prefs import activity_of
    assert activity_of("15-minute walk") == ("walk", "walks")
    assert activity_of("Wind-down before bed") == ("wind_down", "wind-down")
    assert activity_of("10-minute stretch") == ("stretch", "stretching")
    assert activity_of("Read a chapter") == ("read_chapter", "read chapter")


def test_labels_name_the_activity_time_and_days():
    from app.feedback_prefs import label
    assert label("prefer", "morning", "every", "walks") == "Prefer mornings for walks"
    assert label("prefer_not", "evening", "tuesday", "walks") == "Prefer not Tuesday evenings for walks"
    assert label("prefer_not", "midday", "friday", "walks") == "Prefer not Fridays at midday for walks"


def test_preferences_are_saved_changed_and_removed(browser):
    client, headers = browser
    walk = {"title": "15-minute walk", "window": "afternoon", "days": "every"}
    saved = client.post(PREFS, headers=headers, json={**walk, "stance": "prefer_not"}).json
    assert saved["label"] == "Prefer not afternoons for walks" and saved["replaces"] is None
    client.post(PREFS, headers=headers, json={**walk, "stance": "prefer_not"})  # same: no history
    changed = client.post(PREFS, headers=headers, json={**walk, "stance": "prefer"}).json
    assert changed["replaces"] == "Prefer not afternoons for walks"  # newest wins
    body = client.get(PREFS).json
    assert [p["label"] for p in body["preferences"]] == ["Prefer afternoons for walks"]
    assert [(p["label"], p["replaced_by"]) for p in body["previous"]] == [
        ("Prefer not afternoons for walks", "Prefer afternoons for walks")]

    assert client.delete(f"{PREFS}/walk/afternoon/every", headers=headers).status_code == 200
    assert client.delete(f"{PREFS}/walk/afternoon/every", headers=headers).status_code == 404
    body = client.get(PREFS).json
    assert body["preferences"] == []
    assert body["previous"][0]["replaced_by"] is None  # removed
    assert client.post(PREFS, headers=headers, json={**walk, "window": "night"}).status_code == 400


# ---------------------------------------------------------------- used in new plans


def start_hours(items, word="walk"):
    return [int(i["start"][11:13]) for i in items if i["start"] and word in i["title"].lower()]


def test_prefer_not_midday_moves_walks_out_of_midday(browser):
    client, headers = browser
    _, items = planned(client, headers)
    assert any(11 <= h < 14 for h in start_hours(items))  # demo walks land at midday
    client.post(PREFS, headers=headers, json={
        "title": "walk", "window": "midday", "days": "every", "stance": "prefer_not"})
    _, items = planned(client, headers)
    moved = [i for i in items if i["start"] and "walk" in i["title"].lower()]
    assert moved
    for item in moved:  # out of midday, or still there with a note saying why
        assert not 11 <= int(item["start"][11:13]) < 14 or item.get("preference_note")


def test_a_preference_for_another_activity_changes_nothing(browser):
    client, headers = browser
    _, before = planned(client, headers)
    client.post(PREFS, headers=headers, json={
        "title": "stretch", "window": "midday", "days": "every", "stance": "prefer_not"})
    _, after = planned(client, headers)
    assert [i["start"] for i in after] == [i["start"] for i in before]


def test_prefer_mornings_puts_walks_in_the_morning(browser):
    client, headers = browser
    client.post(PREFS, headers=headers, json={
        "title": "walk", "window": "morning", "days": "every", "stance": "prefer"})
    _, items = planned(client, headers)
    later = [i for i in items if i["start"] and "walk" in i["title"].lower()
             and i["date"] > "2026-11-30"]  # today's morning has passed
    assert later and all(8 <= int(i["start"][11:13]) < 11 or i.get("preference_note")
                         for i in later)
    assert any(8 <= int(i["start"][11:13]) < 11 for i in later)


def test_check_in_suggestions_follow_the_activity_preferences(browser):
    client, headers = browser
    session_id, items = checked_in(client, headers)
    for window in ("midday", "afternoon", "evening"):
        client.post(PREFS, headers=headers, json={
            "title": "walk", "window": window, "days": "every", "stance": "prefer_not"})
    suggestion = reflect(client, headers, session_id, items[0]["id"], "schedule_clash",
                         "one_off").json["suggestion"]
    assert 8 <= int(suggestion["start"][11:13]) < 11  # mornings come first


def test_a_weekday_preference_beats_an_every_day_one():
    import datetime as dt

    from app.feedback_prefs import rank
    prefs = [{"activity": "walk", "window": "evening", "days": "every", "stance": "prefer",
              "label": "Prefer evenings for walks"},
             {"activity": "walk", "window": "evening", "days": "tuesday", "stance": "prefer_not",
              "label": "Prefer not Tuesday evenings for walks"}]
    tuesday, wednesday = dt.date(2026, 12, 1), dt.date(2026, 12, 2)
    assert rank(prefs, "walk", tuesday, "evening")[0] == 2
    assert rank(prefs, "walk", wednesday, "evening")[0] == 0
    assert rank(prefs, "walk", tuesday, "morning")[0] == 1


def test_a_preference_that_cant_be_kept_is_noted_not_dropped():
    from app.feedback_prefs import arrange
    prefs = [{"activity": "walk", "window": "midday", "days": "every", "stance": "prefer_not",
              "label": "Prefer not midday for walks"}]
    item = {"id": "walk_1", "title": "15-minute walk", "date": "2026-12-01",
            "start": "2026-12-01T12:00:00+00:00", "end": "2026-12-01T12:15:00+00:00"}
    only_midday = [{"start": "2026-12-01T11:30:00+00:00", "end": "2026-12-01T13:00:00+00:00"}]
    [kept] = arrange([item], prefs, only_midday, "UTC")
    assert kept["start"] == item["start"]
    assert kept["preference_note"] == ("Couldn\u2019t keep \u201cprefer not midday for walks\u201d: "
                                       "no other free time that day.")
    more = only_midday + [{"start": "2026-12-01T15:00:00+00:00", "end": "2026-12-01T16:00:00+00:00"}]
    [moved] = arrange([item], prefs, more, "UTC")
    assert moved["start"] == "2026-12-01T15:00:00+00:00" and "preference_note" not in moved


# ---------------------------------------------------------------- learned from "Did it"


def done_plan(client, headers):
    session_id, items = planned(client, headers)
    client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    return client.post(f"{ROUTE}/outcomes", headers=headers, json={
        "session_id": session_id,
        "outcomes": [{"item_id": i["id"], "outcome": "done"} for i in items]}).json, items


def test_two_did_its_learn_a_prefer(browser):
    client, headers = browser
    first, _ = done_plan(client, headers)
    assert first["learned"] == []  # one time is not a pattern
    second, items = done_plan(client, headers)
    labels = [p["label"] for p in second["learned"]]
    assert labels and all(label.startswith("Prefer ") and "for walks" in label for label in labels)
    saved = client.get(PREFS).json["preferences"]
    assert {p["source"] for p in saved} == {"learned"}


def test_learning_never_overrides_a_prefer_not(browser):
    client, headers = browser
    for window in ("morning", "midday", "afternoon", "evening"):
        client.post(PREFS, headers=headers, json={
            "title": "walk", "window": window, "days": "every", "stance": "prefer_not"})
    done_plan(client, headers)
    second, _ = done_plan(client, headers)
    learned_every_day = [p for p in second["learned"] if p["days"] == "every"]
    assert learned_every_day == []


# ---------------------------------------------------------------- the model sees them


def test_both_planning_prompts_include_saved_preferences():
    from app import proactive_agent, reactive_agent
    saved = [{"activity": "walks", "time_of_day": "afternoon", "days": "every",
              "stance": "prefer_not", "label": "Prefer not afternoons for walks"}]
    reactive_context = {k: [] for k in ("comparisons", "flagged", "answers",
                                        "upcoming_calendar", "free_gaps")}
    reactive_context.update(today="2026-11-30", timezone="UTC", plan_window={},
                            preferences=saved)
    prompt = reactive_agent.second_prompt(reactive_context)
    assert "Prefer not afternoons for walks" in prompt and "saved timing preferences" in prompt
    proactive_context = {k: [] for k in ("baselines", "anticipations", "feedback",
                                         "planning_for", "upcoming_calendar", "free_gaps",
                                         "day_load")}
    proactive_context.update(today="2026-11-30", timezone="UTC", window={}, preferences=saved)
    prompt = proactive_agent.second_prompt(proactive_context)
    assert "Prefer not afternoons for walks" in prompt and "saved timing preferences" in prompt


# ---------------------------------------------------------------- Look ahead check-in


def test_look_ahead_plans_get_the_same_check_in(browser):
    client, headers = browser
    plan = client.post("/api/v1/proactive/look-ahead", headers=headers,
                       json={"n_days": 7, "collect_feedback": False}).json
    assert plan["status"] == "plan"
    started = client.post("/api/v1/proactive/start", headers=headers,
                          json={"session_id": plan["session_id"]})
    assert started.status_code == 200, started.json
    mine = client.get(f"{ROUTE}/checkins?journey=proactive").json["checkins"]
    assert [c["session_id"] for c in mine] == [plan["session_id"]]
    assert mine[0]["journey"] == "proactive"
    assert client.get(f"{ROUTE}/checkins?journey=reactive").json["checkins"] == []
    items = plan["plan"]["items"]
    saved = client.post(f"{ROUTE}/outcomes", headers=headers, json={
        "journey": "proactive", "session_id": plan["session_id"],
        "outcomes": [{"item_id": i["id"], "outcome": "skipped"} for i in items]})
    assert saved.json["status"] == "saved"
    assert client.get(f"{ROUTE}/checkins?journey=proactive").json["checkins"] == []
