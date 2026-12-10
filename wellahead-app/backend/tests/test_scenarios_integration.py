from datetime import date, timedelta

import pytest
from conftest import csrf_headers

from app import scenarios

DIAGNOSE = "/api/v1/reactive/diagnose"


def choose(client, headers, scenario):
    reply = client.put("/api/v1/demo/scenario", headers=headers, json={"scenario": scenario})
    assert reply.status_code == 200
    return reply


@pytest.mark.parametrize(
    ("scenario", "status", "flagged"),
    [
        ("steady", "no_change", set()),
        ("exam_crunch", "questions", {"sleep"}),
        ("packed_week", "questions", {"steps"}),
        ("watch_off", "questions", {"steps"}),
        ("unwell", "questions", {"steps", "sleep"}),
        ("late_nights", "questions", {"sleep"}),
    ],
)
def test_each_scenario_surfaces_its_own_disruption(demo, scenario, status, flagged):
    headers = csrf_headers(demo)
    choose(demo, headers, scenario)
    result = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7}).json
    assert result["status"] == status
    assert {c["metric"] for c in result["comparisons"] if c["flagged"]} == flagged


def test_scenarios_explain_themselves_in_the_calendar_and_context(demo):
    headers = csrf_headers(demo)
    choose(demo, headers, "exam_crunch")
    result = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7}).json
    categories = {b.get("category") for d in result["past_calendar"]["days"] for b in d["busy"]}
    assert {"study", "exams"} <= categories  # categories survive grouping by day
    bedtime = next(c for c in result["context_measures"] if c["metric"] == "bedtime")
    assert bedtime["change"] >= 60  # falling asleep at least an hour later
    assert "later than usual" in result["questions"][0]["text"]
    # Study blocks run past midnight on the crunch nights, so those are the late ones named,
    # ahead of an ordinary evening that finished at 8 or 9 PM.
    today = date.fromisoformat(demo.get("/api/v1/session").json["today"])
    crunch = {(today - timedelta(days=age)).strftime("%A") for age in (2, 3, 4, 5)}
    named = result["questions"][0]["text"].split("ran late on ")[1].split(".")[0]
    assert {part.strip() for part in named.replace(" and ", ",").split(",")} <= crunch

    choose(demo, headers, "watch_off")
    steps = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7}).json["comparisons"][0]
    assert [d["value"] for d in steps["daily"]].count(None) == 3  # missing stays missing


def test_a_chosen_scenario_carries_through_every_screen(demo):
    headers = csrf_headers(demo)
    today = date.fromisoformat(demo.get("/api/v1/session").json["today"])
    window = {"start_date": (today.replace(day=1)).isoformat(), "end_date": today.isoformat()}
    before = demo.get("/api/v1/health/days", query_string=window).json
    choose(demo, headers, "packed_week")
    assert demo.get("/api/v1/session").json["demo_scenario"] == "packed_week"
    after = demo.get("/api/v1/health/days", query_string=window).json
    assert after != before  # the dashboard reads the scenario too
    look = demo.post("/api/v1/proactive/look-ahead", headers=headers,
                     json={"n_days": 7, "reference_days": 7}).json
    # The look ahead reads the scenario's packed weekdays and the 7-day usual window.
    ahead = {b.get("category") for d in look["upcoming_calendar"]["days"] for b in d["busy"]}
    assert "work" in ahead
    span = (date.fromisoformat(look["reference"]["end_date"])
            - date.fromisoformat(look["reference"]["start_date"]))
    assert span.days == 7

    choose(demo, headers, None)
    assert demo.get("/api/v1/health/days", query_string=window).json == before
    assert demo.put("/api/v1/demo/scenario", headers=headers,
                    json={"scenario": "made_up"}).status_code == 400


@pytest.mark.parametrize("days", [7, 14])
def test_the_usual_window_choice_reaches_both_journeys(demo, days):
    headers = csrf_headers(demo)
    result = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7, "reference_days": days}).json
    reference = result["reference"]
    assert reference["reference_days"] == days
    span = date.fromisoformat(reference["end_date"]) - date.fromisoformat(reference["start_date"])
    assert span.days == days
    periods = [d["period"] for d in result["comparisons"][0]["history"]]
    assert periods.count("usual") == days
    dashboard = demo.get(f"/api/v1/baselines?days={days}").json
    assert result["comparisons"][0]["usual"] == dashboard["metrics"][0]["usual"]
    assert demo.post(DIAGNOSE, headers=headers,
                     json={"n_days": 7, "reference_days": 10}).status_code == 400


def test_context_measures_are_charted_but_never_flag_a_check_in(demo):
    headers = csrf_headers(demo)
    choose(demo, headers, "unwell")
    result = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7}).json
    measures = {c["metric"]: c for c in result["context_measures"]}
    assert set(measures) == {"bedtime", "wake_time", "active_zone_minutes", "resting_hr"}
    assert all("flagged" not in c for c in measures.values())
    assert measures["resting_hr"]["change"] > 0
    assert measures["active_zone_minutes"]["history"][-1]["period"] == "recent"
    assert not any("heart" in q["text"].lower() for q in result["questions"])


def test_scenario_values_are_repeatable():
    day, today = date(2026, 12, 7), date(2026, 12, 10)
    for name in scenarios.SCENARIOS:
        assert scenarios.day_values(name, day, today) == scenarios.day_values(name, day, today)
