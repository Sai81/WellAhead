from datetime import datetime, timedelta

import pytest
from conftest import csrf_headers

from app import create_app, reactive
from app.contracts import METRICS
from app.reactive import PlanItem, validate_plan
from app.reactive_agent import RuleBasedAgent

ROUTE = "/api/v1/reactive"


@pytest.fixture
def browser(demo):
    return demo, csrf_headers(demo)


def diagnose(client, headers, **body):
    return client.post(f"{ROUTE}/diagnose", headers=headers, json={"n_days": 7, **body})


def answers_for(result, option_id=None, **extra):
    """One answer per question the check-in asked.

    Every routine can flag now, so a check-in asks up to MAX_QUESTIONS questions and the answer
    route requires one answer each. Naming q_steps alone would break whenever the fixtures move.
    Where `option_id` isn't offered by a question, that question takes its own first option.
    """
    answers = []
    for question in result["questions"]:
        offered = {option["id"] for option in question["options"]}
        chosen = option_id if option_id in offered else question["options"][0]["id"]
        answers.append({"question_id": question["id"], "option_id": chosen, **extra})
    return answers


def overlaps(item, busy):
    start, end = datetime.fromisoformat(item["start"]), datetime.fromisoformat(item["end"])
    return any(
        start < datetime.fromisoformat(b["end"]) and datetime.fromisoformat(b["start"]) < end
        for b in busy
    )


def test_flagged_steps_lead_to_questions_then_a_plan_that_avoids_busy_times(browser):
    client, headers = browser
    result = diagnose(client, headers).json
    assert result["status"] == "questions"
    by_metric = {c["metric"]: c for c in result["comparisons"]}
    assert set(by_metric) == set(METRICS)  # every routine is compared, flagged or not
    steps = by_metric["steps"]
    assert steps["flagged"] and steps["direction"] == "lower" and steps["usable_days"] == 6
    assert None in [day["value"] for day in steps["daily"]]  # a missing day stays missing
    assert not by_metric["sleep"]["flagged"]
    assert result["questions"][0]["id"] == "q_steps"  # the biggest move leads
    assert {"unwell", "other"} <= {o["id"] for o in result["questions"][0]["options"]}

    planned = client.post(
        f"{ROUTE}/answer",
        headers=headers,
        json={"session_id": result["session_id"],
              "answers": answers_for(result, "desk")},
    ).json
    assert planned["status"] == "plan"
    plan = planned["plan"]
    busy = [b for day in plan["calendar"]["days"] for b in day["busy"]]
    timed = [item for item in plan["items"] if item["start"]]
    assert timed and busy
    assert not any(overlaps(item, busy) for item in timed)
    assert all(plan["window"]["start_date"] <= i["date"] < plan["window"]["end_date"]
               for i in plan["items"])

    started = client.post(f"{ROUTE}/start", headers=headers,
                          json={"session_id": result["session_id"]})
    assert started.json["status"] == "started"
    assert started.json["calendar_events_added"] == len(timed)
    again = client.post(f"{ROUTE}/start", headers=headers,
                        json={"session_id": result["session_id"]})
    assert again.status_code == 409
    query = plan["window"] | {"timezone": "UTC"}
    blocks = client.get("/api/v1/calendar/busy", query_string=query).json["busy"]
    added = [b for b in blocks if b.get("source") == "wellahead"]
    assert [(b["title"], datetime.fromisoformat(b["start"])) for b in added] == sorted(
        [(i["title"], datetime.fromisoformat(i["start"])) for i in timed], key=lambda entry: entry[1]
    )
    other = client.application.test_client()
    other_blocks = other.get("/api/v1/calendar/busy", query_string=query).json["busy"]
    assert not any(b.get("source") == "wellahead" for b in other_blocks)


def test_sessions_belong_to_one_browser(browser):
    client, headers = browser
    result = diagnose(client, headers).json
    session_id = result["session_id"]
    other = client.application.test_client()
    reply = other.post(
        f"{ROUTE}/answer",
        headers=csrf_headers(other),
        json={"session_id": session_id,
              "answers": answers_for(result, "desk")},
    )
    assert reply.status_code == 404


def test_sparse_history_and_bad_input_are_refused_without_a_session(browser):
    client, headers = browser
    sparse = diagnose(client, headers, health_scenario="sparse").json
    assert sparse["status"] == "insufficient_data" and "session_id" not in sparse
    assert diagnose(client, headers, n_days=8).status_code == 400
    assert client.post(f"{ROUTE}/diagnose", json={"n_days": 7}).status_code == 403  # no CSRF

    result = diagnose(client, headers).json
    session_id = result["session_id"]
    for answers in (
        [{"question_id": "q_steps", "option_id": "made_up"}],
        [{"question_id": "q_steps", "option_id": "other"}],  # needs a few words
        [{"question_id": "q_sleep", "option_id": "desk"}],
    ):
        reply = client.post(f"{ROUTE}/answer", headers=headers,
                            json={"session_id": session_id, "answers": answers})
        assert reply.status_code == 400


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ({"option_id": "unwell"}, reactive.SAFETY_MESSAGE),
        ({"option_id": "other", "free_text": "I've had a fever all week"}, reactive.SAFETY_MESSAGE),
        ({"option_id": "other", "free_text": "honestly I want to die"}, reactive.CRISIS_MESSAGE),
    ],
)
def test_health_concerns_exit_routine_coaching(browser, answer, expected):
    client, headers = browser
    result = diagnose(client, headers).json
    session_id = result["session_id"]
    reply = client.post(
        f"{ROUTE}/answer",
        headers=headers,
        json={"session_id": session_id, "answers": answers_for(result, **answer)},
    ).json
    assert reply == {"status": "safety", "message": expected}


def test_unknown_calendar_still_plans_without_fixed_times(browser):
    client, headers = browser
    result = diagnose(client, headers, calendar_scenario="denied", clarify=False).json
    assert result["status"] == "plan"
    assert result["past_calendar"]["status"] == "unavailable"
    assert result["plan"]["calendar"]["days"] is None
    assert result["plan"]["items"] and all(i["start"] is None for i in result["plan"]["items"])
    started = client.post(f"{ROUTE}/start", headers=headers,
                          json={"session_id": result["session_id"]})
    assert started.json["calendar_events_added"] == 0


def test_watch_off_defers_activity_suggestions(browser):
    client, headers = browser
    result = diagnose(client, headers).json
    session_id = result["session_id"]
    plan = client.post(
        f"{ROUTE}/answer",
        headers=headers,
        json={"session_id": session_id,
              "answers": answers_for(result, "watch_off")},
    ).json["plan"]
    # Incomplete records can't support an activity plan, so only the wear reminder is offered.
    assert [item["id"] for item in plan["items"]] == ["watch"]
    assert plan["dropped"] == 0


def test_revising_moves_a_walk_off_the_rejected_time_and_other_items(browser):
    client, headers = browser
    result = diagnose(client, headers, clarify=False).json
    items = {i["id"]: i for i in result["plan"]["items"]}
    original = items["walk_1"]
    reply = client.post(
        f"{ROUTE}/revise", headers=headers,
        json={"session_id": result["session_id"], "item_id": "walk_1", "reason_id": "other_plans"},
    )
    revised = reply.json["item"]
    assert revised["revised"] and revised["date"] != original["date"]
    assert revised["date"] != items["walk_2"]["date"]


def test_stable_routine_reports_no_change(tmp_path, clock, monkeypatch):
    real = reactive.read_health

    def steady(user, window, today, mode, scenario):
        snapshot = real(user, window, today, mode, scenario)
        # Every routine held flat, not just the two: any one of them drifting is a change.
        steady_day = {"steps": 6900, "sleep_minutes": 450, "bedtime": 1410, "wake_time": 440,
                      "active_zone_minutes": 25, "resting_hr": 58,
                      "workout_minutes": 30, "calories_out": 1980}
        for day in snapshot["days"]:
            day.update(steady_day)
        return snapshot

    monkeypatch.setattr(reactive, "read_health", steady)
    client = create_app({"MODE": "test", "DATA_DIR": tmp_path, "CLOCK": lambda: clock[0],
                         "TESTING": True}).test_client()
    result = diagnose(client, csrf_headers(client)).json
    assert result["status"] == "no_change"
    assert result["message"].startswith("Your routines are on track")
    assert not any(c["flagged"] for c in result["comparisons"])


@pytest.mark.parametrize(
    ("changes", "title"),
    [
        ({"workout_minutes": "lower"}, "15-minute brisk walk"),
        ({"active_zone_minutes": "lower", "resting_hr": "higher"}, "15-minute brisk walk"),
        ({"bedtime": "higher"}, "Go to bed 20 minutes earlier"),
        ({"resting_hr": "higher"}, "Keep to your usual routine, then check in again"),
        ({"workout_minutes": "higher", "resting_hr": "higher"},
         "Keep to your usual routine, then check in again"),
        # The one case where "nothing to fix" is true.
        ({"steps": "higher", "workout_minutes": "higher"}, "Keep what’s working this week"),
    ],
)
def test_only_a_good_change_is_called_nothing_to_fix(changes, title):
    plan = RuleBasedAgent().recovery_plan({
        "comparisons": [{"metric": m, "direction": d, "flagged": True} for m, d in changes.items()],
        "plan_window": {"start_date": "2026-11-30", "end_date": "2026-12-07"},
        "free_gaps": [],
    })
    assert [item["title"] for item in plan] == [title]
    assert ("nothing to fix" in plan[0]["rationale"]) == (title == "Keep what’s working this week")
    PlanItem.model_validate(plan[0])


@pytest.mark.parametrize(("length", "kept"), [(94, 1), (120, 1), (121, 0)])
def test_a_title_a_little_over_what_the_model_was_asked_for_is_kept(length, kept):
    start = datetime(2026, 11, 30).date()
    items, dropped = validate_plan(
        [{"id": "sleep", "date": "2026-11-30", "title": "x" * length, "rationale": "Because"}],
        {"days": []}, start, start + timedelta(days=7))
    assert (len(items), dropped) == (kept, 1 - kept)


class SloppyAgent(RuleBasedAgent):
    def follow_up_questions(self, context):
        good = super().follow_up_questions(context)
        return [{"id": "Bad Id", "text": "?", "options": []}, *good, *good]

    def recovery_plan(self, context):
        busy = datetime.fromisoformat(context["upcoming_calendar"]["days"][1]["busy"][0]["start"])
        return [
            *super().recovery_plan(context),
            {"id": "clash", "date": busy.date().isoformat(), "start": busy.isoformat(),
             "end": (busy + timedelta(minutes=15)).isoformat(),
             "title": "Walk", "rationale": "In a busy block"},
            {"id": "late", "date": "2030-01-01", "title": "Out of range", "rationale": "x"},
            {"title": "Missing fields"},
        ]


def test_agent_output_is_validated_before_it_reaches_the_student(tmp_path, clock):
    client = create_app({"MODE": "test", "DATA_DIR": tmp_path, "CLOCK": lambda: clock[0],
                         "TESTING": True, "REACTIVE_AGENT": SloppyAgent()}).test_client()
    headers = csrf_headers(client)
    result = diagnose(client, headers).json
    # The bad and duplicate questions the agent wrote are dropped; what's left is written by
    # the rules, one per flagged routine.
    assert result["questions"][0]["id"] == "q_steps"
    assert all(q["id"].startswith("q_") for q in result["questions"])
    plan = client.post(
        f"{ROUTE}/answer", headers=headers,
        json={"session_id": result["session_id"],
              "answers": answers_for(result, "desk")},
    ).json["plan"]
    assert plan["dropped"] == 3
    assert {"clash", "late"}.isdisjoint(i["id"] for i in plan["items"])


def test_start_rechecks_the_calendar(browser, monkeypatch):
    client, headers = browser
    result = diagnose(client, headers, clarify=False).json
    walk = next(i for i in result["plan"]["items"] if i["start"])
    real = reactive.read_calendar

    def now_busy(*args):
        calendar = real(*args)
        calendar["busy"] = [*(calendar["busy"] or []), {"start": walk["start"], "end": walk["end"]}]
        return calendar

    monkeypatch.setattr(reactive, "read_calendar", now_busy)
    reply = client.post(f"{ROUTE}/start", headers=headers,
                        json={"session_id": result["session_id"]})
    assert reply.status_code == 409 and reply.json["error"]["code"] == "calendar_conflict"


def test_comparisons_carry_a_day_by_day_history_for_charts(browser):
    client, headers = browser
    result = diagnose(client, headers, n_days=5).json
    for comparison in result["comparisons"]:
        history = comparison["history"]
        periods = [day["period"] for day in history]
        assert history[0]["date"] == result["reference"]["start_date"]
        assert periods.count("usual") == 14 and periods.count("recent") == 5
        assert periods.count("between") == 2  # n under 7 leaves a gap before Your usual
        assert [d["value"] for d in history if d["period"] == "recent"] == [
            d["value"] for d in comparison["daily"]
        ]
    steps = result["comparisons"][0]["history"]
    assert any(day["value"] is None for day in steps)  # missing stays missing
