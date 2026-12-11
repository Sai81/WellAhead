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
        # Every routine can flag now, so each scenario moves the whole family its disruption
        # touches: a late night takes bedtime with it, and a week with no room for a session
        # takes the workout and the hard minutes.
        ("exam_crunch", "questions",
         {"sleep", "bedtime", "active_zone_minutes", "workout_minutes"}),
        ("packed_week", "questions", {"steps", "active_zone_minutes", "workout_minutes"}),
        ("watch_off", "questions", {"steps", "active_zone_minutes"}),
        ("unwell", "questions",
         {"steps", "sleep", "resting_hr", "active_zone_minutes", "workout_minutes",
          "calories_out"}),
        ("late_nights", "questions", {"sleep", "bedtime", "workout_minutes"}),
    ],
)
def test_each_scenario_surfaces_its_own_disruption(demo, scenario, status, flagged):
    headers = csrf_headers(demo)
    choose(demo, headers, scenario)
    result = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7}).json
    assert result["status"] == status
    assert {c["metric"] for c in result["comparisons"] if c["flagged"]} == flagged


@pytest.mark.parametrize("scenario", scenarios.SCENARIOS)
def test_no_hour_is_booked_twice(scenario):
    # Any weekday can be the demo day, and each lines the disruption up with other classes.
    for weekday in range(7):
        today = date(2026, 12, 7) + timedelta(days=weekday)
        blocks = sorted(
            (offset * 24 + start, offset * 24 + end)
            for offset in range(-7, 15)
            for start, end, _ in scenarios.day_blocks(
                scenario, today + timedelta(days=offset), today)
        )
        for (_, end), (start, _) in zip(blocks, blocks[1:], strict=False):
            assert end <= start


def test_scenarios_explain_themselves_in_the_calendar_and_context(demo):
    headers = csrf_headers(demo)
    choose(demo, headers, "exam_crunch")
    result = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7}).json
    categories = {b.get("category") for d in result["past_calendar"]["days"] for b in d["busy"]}
    assert {"study", "exams"} <= categories  # categories survive grouping by day
    bedtime = next(c for c in result["comparisons"] if c["metric"] == "bedtime")
    assert bedtime["shift"] >= 60  # falling asleep at least an hour later
    # Bedtime is its own routine now, so the late nights are its question rather than a clause
    # tacked onto the sleep one.
    asked = {q["id"]: q["text"] for q in result["questions"]}
    assert "later than your usual" in asked["q_bedtime"]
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


def test_every_fitbit_reading_is_a_routine_of_its_own(demo):
    """What used to be read-only "context measures" are full routines: compared, charted and
    able to raise a question. Resting heart rate is the one that needs watching, so it is the
    one asserted here: it may report the number, never what the number means."""
    headers = csrf_headers(demo)
    choose(demo, headers, "unwell")
    result = demo.post(DIAGNOSE, headers=headers, json={"n_days": 7}).json
    routines = {c["metric"]: c for c in result["comparisons"]}
    assert {"bedtime", "wake_time", "active_zone_minutes", "resting_hr"} <= set(routines)
    assert routines["resting_hr"]["flagged"] and routines["resting_hr"]["change"] > 0
    assert routines["active_zone_minutes"]["history"][-1]["period"] == "recent"
    assert result["context_measures"] == []  # the old read-only path carries nothing now
    hr_questions = [q for q in result["questions"] if q["id"] == "q_resting_hr"]
    for question in hr_questions:
        assert "rate" in question["text"].lower()
        # It reports the reading and asks what was different; it never names a cause.
        assert not any(word in question["text"].lower()
                       for word in ("illness", "infection", "fever", "symptom", "condition"))


def test_scenario_values_are_repeatable():
    day, today = date(2026, 12, 7), date(2026, 12, 10)
    for name in scenarios.SCENARIOS:
        assert scenarios.day_values(name, day, today) == scenarios.day_values(name, day, today)
