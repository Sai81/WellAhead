from datetime import datetime, timedelta

import pytest
from conftest import csrf_headers

from app import create_app, proactive, reactive
from app.proactive_agent import RuleBasedProactiveAgent

ROUTE = "/api/v1/proactive"


@pytest.fixture
def browser(demo):
    return demo, csrf_headers(demo)


def look_ahead(client, headers, **body):
    return client.post(f"{ROUTE}/look-ahead", headers=headers, json={"n_days": 7, **body})


def agree(result):
    return [
        {"anticipation_id": a["id"], "option_id": "agree"} for a in result["anticipations"]
    ]


def overlaps(item, busy):
    start, end = datetime.fromisoformat(item["start"]), datetime.fromisoformat(item["end"])
    return any(
        start < datetime.fromisoformat(b["end"]) and datetime.fromisoformat(b["start"]) < end
        for b in busy
    )


def test_a_loaded_week_is_anticipated_then_planned_inside_the_window(browser):
    client, headers = browser
    result = look_ahead(client, headers).json
    assert result["status"] == "anticipations"
    # Every anticipation names a baseline that has a usual, and days inside the window.
    usual = {b["metric"] for b in result["baselines"] if b["usual"] is not None}
    assert {"steps", "sleep"} <= usual  # every routine with a baseline is in play
    for item in result["anticipations"]:
        assert item["metric"] in usual
        assert all(
            result["window"]["start_date"] <= day < result["window"]["end_date"]
            for day in item["dates"]
        )
    assert {"agree", "disagree", "unwell"} <= {o["id"] for o in result["feedback_options"]}

    planned = client.post(
        f"{ROUTE}/feedback",
        headers=headers,
        json={"session_id": result["session_id"], "feedback": agree(result)},
    ).json
    assert planned["status"] == "plan"
    plan = planned["plan"]
    busy = [b for day in plan["calendar"]["days"] for b in day["busy"]]
    timed = [item for item in plan["items"] if item["start"]]
    assert timed and busy
    assert not any(overlaps(item, busy) for item in timed)
    assert all(
        plan["window"]["start_date"] <= i["date"] < plan["window"]["end_date"]
        for i in plan["items"]
    )

    started = client.post(
        f"{ROUTE}/start", headers=headers, json={"session_id": result["session_id"]}
    )
    assert started.json["status"] == "started"
    assert started.json["calendar_events_added"] == len(timed)
    again = client.post(
        f"{ROUTE}/start", headers=headers, json={"session_id": result["session_id"]}
    )
    assert again.status_code == 409
    after = look_ahead(client, headers).json["upcoming_calendar"]
    added = [b for day in after["days"] for b in day["busy"] if b.get("source") == "wellahead"]
    assert [(b["title"], datetime.fromisoformat(b["start"])) for b in added] == sorted(
        [(i["title"], datetime.fromisoformat(i["start"])) for i in timed], key=lambda entry: entry[1]
    )


def test_the_forward_window_is_also_the_plan_window(browser):
    """The reactive journey plans a fixed 3 days; here n sets both windows."""
    client, headers = browser
    for n in (3, 14):
        result = look_ahead(client, headers, n_days=n).json
        window = result["window"]
        span = (
            datetime.fromisoformat(window["end_date"])
            - datetime.fromisoformat(window["start_date"])
        ).days
        assert span == n
        assert len(result["day_load"]) == n
        planned = client.post(
            f"{ROUTE}/feedback",
            headers=headers,
            json={"session_id": result["session_id"], "feedback": agree(result)},
        ).json["plan"]
        assert planned["window"] == window


def test_day_load_counts_open_time_inside_active_hours_only(browser):
    client, headers = browser
    load = {day["date"]: day for day in look_ahead(client, headers).json["day_load"]}
    packed = max(load.values(), key=lambda day: day["busy_minutes"])
    # The demo's heaviest day runs 8 AM to 7 PM, leaving one hour before 8 PM.
    assert packed["busy_minutes"] == 660
    assert packed["open_minutes"] == 60
    assert packed["longest_gap_minutes"] == 60
    free = min(load.values(), key=lambda day: day["busy_minutes"])
    assert free["busy_minutes"] == 0 and free["open_minutes"] == 720
    assert free["first_start"] is None and free["last_end"] is None


def test_signals_are_computed_not_claimed(browser):
    client, headers = browser
    result = look_ahead(client, headers).json
    signals, load = result["signals"], {d["date"]: d for d in result["day_load"]}
    assert all(load[day]["busy_minutes"] >= proactive.HEAVY_MINUTES for day in signals["heavy_days"])
    assert all(
        load[day]["open_minutes"] < proactive.SQUEEZED_MINUTES for day in signals["squeezed_days"]
    )
    assert all(
        int(load[day]["last_end"][11:13]) >= proactive.LATE_HOUR for day in signals["late_days"]
    )
    assert all(
        int(load[day]["first_start"][11:13]) < proactive.EARLY_HOUR for day in signals["early_days"]
    )
    # Each anticipation's reasoning quotes the calendar, so it can be checked against the figures.
    assert all(item["reasoning"] for item in result["anticipations"])


@pytest.mark.parametrize(
    ("family", "dates", "said"),
    [
        ("late", ["2026-12-03"], "Thursday runs until 8 PM"),
        ("late", ["2026-12-03", "2026-12-04"], "Thursday and Friday run as late as 9:30 PM"),
        ("early", ["2026-12-03", "2026-12-04"], "Thursday and Friday start as early as 7 AM"),
        ("squeezed", ["2026-12-03"], "Thursday is booked for 5h"),
    ],
)
def test_a_signal_is_explained_by_what_raised_it(family, dates, said):
    load = {
        "2026-12-03": {"date": "2026-12-03", "busy_minutes": 300,
                       "first_start": "2026-12-03T07:00:00-05:00",
                       "last_end": "2026-12-03T20:00:00-05:00"},
        "2026-12-04": {"date": "2026-12-04", "busy_minutes": 60,
                       "first_start": "2026-12-04T07:45:00-05:00",
                       "last_end": "2026-12-04T21:30:00-05:00"},
    }
    assert RuleBasedProactiveAgent._signal(family, [load[d] for d in dates]) == said


def test_disagreeing_with_everything_plans_nothing(browser):
    client, headers = browser
    result = look_ahead(client, headers).json
    reply = client.post(
        f"{ROUTE}/feedback",
        headers=headers,
        json={
            "session_id": result["session_id"],
            "feedback": [
                {"anticipation_id": a["id"], "option_id": "disagree"}
                for a in result["anticipations"]
            ],
        },
    ).json
    assert reply["status"] == "dismissed"


def test_one_dismissal_still_plans_for_the_rest(browser):
    client, headers = browser
    result = look_ahead(client, headers).json
    anticipations = result["anticipations"]
    assert len(anticipations) >= 2, "the demo week should raise both baselines"
    dropped = anticipations[1]
    plan = client.post(
        f"{ROUTE}/feedback",
        headers=headers,
        json={
            "session_id": result["session_id"],
            # Every anticipation raised needs a view, and the look ahead now raises one per
            # routine it can see a risk to, so the rest are agreed with.
            "feedback": [
                {"anticipation_id": a["id"],
                 "option_id": "covered" if a["id"] == dropped["id"] else "agree"}
                for a in anticipations
            ],
        },
    ).json["plan"]
    assert plan["items"]
    assert all(dropped["id"] not in i["evidence_refs"] for i in plan["items"])


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        # The safety exit is the reactive journey's, reached through the same option id and
        # free-text checks, so both screens behave identically here.
        ({"option_id": "unwell"}, reactive.SAFETY_MESSAGE),
        (
            {"option_id": "other", "free_text": "I've been ill since Monday"},
            reactive.SAFETY_MESSAGE,
        ),
        ({"option_id": "other", "free_text": "honestly I want to die"}, reactive.CRISIS_MESSAGE),
    ],
)
def test_health_concerns_exit_routine_planning(browser, answer, expected):
    client, headers = browser
    result = look_ahead(client, headers).json
    reply = client.post(
        f"{ROUTE}/feedback",
        headers=headers,
        json={
            "session_id": result["session_id"],
            "feedback": [
                {"anticipation_id": a["id"], **({**answer} if i == 0 else {"option_id": "agree"})}
                for i, a in enumerate(result["anticipations"])
            ],
        },
    ).json
    assert reply == {"status": "safety", "message": expected}


def test_an_unreadable_calendar_ends_the_journey(browser):
    """Unlike the reactive check-in, there is nothing to reason from without the calendar."""
    client, headers = browser
    result = look_ahead(client, headers, calendar_scenario="denied").json
    assert result["status"] == "calendar_unavailable"
    assert result["upcoming_calendar"]["days"] is None
    assert "session_id" not in result


def test_an_empty_calendar_raises_nothing(browser):
    client, headers = browser
    result = look_ahead(client, headers, calendar_scenario="empty").json
    assert result["status"] == "steady"
    assert "session_id" not in result


def test_sparse_history_stops_before_the_calendar_is_read(browser):
    client, headers = browser
    result = look_ahead(client, headers, health_scenario="sparse").json
    assert result["status"] == "insufficient_baselines"
    assert all(item["usual"] is None for item in result["baselines"])
    assert "upcoming_calendar" not in result


def test_bad_input_is_refused_without_a_session(browser):
    client, headers = browser
    assert look_ahead(client, headers, n_days=2).status_code == 400
    assert look_ahead(client, headers, n_days=15).status_code == 400
    assert client.post(f"{ROUTE}/look-ahead", json={"n_days": 7}).status_code == 403  # no CSRF

    result = look_ahead(client, headers).json
    first = result["anticipations"][0]["id"]
    for feedback in (
        [{"anticipation_id": first, "option_id": "made_up"}],
        [{"anticipation_id": first, "option_id": "other"}],  # needs a few words
        [{"anticipation_id": "not_a_real_id", "option_id": "agree"}],
        [{"anticipation_id": first, "option_id": "agree"}],  # one short of the full set
    ):
        reply = client.post(
            f"{ROUTE}/feedback",
            headers=headers,
            json={"session_id": result["session_id"], "feedback": feedback},
        )
        assert reply.status_code == 400


def test_sessions_belong_to_one_browser(browser):
    client, headers = browser
    result = look_ahead(client, headers).json
    other = client.application.test_client()
    reply = other.post(
        f"{ROUTE}/feedback",
        headers=csrf_headers(other),
        json={"session_id": result["session_id"], "feedback": agree(result)},
    )
    assert reply.status_code == 404


def test_skipping_feedback_plans_straight_away(browser):
    """The no-feedback arm of the paired comparison."""
    client, headers = browser
    result = look_ahead(client, headers, collect_feedback=False).json
    assert result["status"] == "plan"
    assert result["plan"]["items"]
    assert "feedback_options" not in result


def test_revising_moves_an_item_off_the_rejected_time(browser):
    client, headers = browser
    result = look_ahead(client, headers, collect_feedback=False).json
    timed = next(i for i in result["plan"]["items"] if i["start"])
    reply = client.post(
        f"{ROUTE}/revise",
        headers=headers,
        json={
            "session_id": result["session_id"],
            "item_id": timed["id"],
            "reason_id": "other_plans",
        },
    )
    assert reply.status_code in {200, 422}
    if reply.status_code == 200:
        revised = reply.json["item"]
        assert revised["revised"]
        assert revised["start"] != timed["start"]


def test_start_rechecks_the_calendar(browser, monkeypatch):
    client, headers = browser
    result = look_ahead(client, headers, collect_feedback=False).json
    timed = next(i for i in result["plan"]["items"] if i["start"])
    real = proactive.read_calendar

    def now_busy(*args):
        calendar = real(*args)
        calendar["busy"] = [
            *(calendar["busy"] or []),
            {"start": timed["start"], "end": timed["end"]},
        ]
        return calendar

    monkeypatch.setattr(proactive, "read_calendar", now_busy)
    reply = client.post(
        f"{ROUTE}/start", headers=headers, json={"session_id": result["session_id"]}
    )
    assert reply.status_code == 409 and reply.json["error"]["code"] == "calendar_conflict"


class SloppyAgent(RuleBasedProactiveAgent):
    """Replies the validator has to reject: bad ids, unknown metrics, out-of-window dates."""

    def anticipations(self, context):
        good = super().anticipations(context)
        first = context["day_load"][0]["date"]
        return [
            {"id": "Bad Id", "metric": "steps", "dates": [first], "reasoning": "x"},
            {"id": "ant_cal", "metric": "calories", "dates": [first], "reasoning": "x"},
            {"id": "ant_far", "metric": "steps", "dates": ["2030-01-01"], "reasoning": "x"},
            *good,
            *good,  # duplicate metrics
        ]

    def mitigation_plan(self, context):
        busy = datetime.fromisoformat(context["upcoming_calendar"]["days"][1]["busy"][0]["start"])
        return [
            *super().mitigation_plan(context),
            {"id": "clash", "date": busy.date().isoformat(), "start": busy.isoformat(),
             "end": (busy + timedelta(minutes=15)).isoformat(),
             "title": "Walk", "rationale": "In a busy block"},
            {"id": "late", "date": "2030-01-01", "title": "Out of range", "rationale": "x"},
            {"title": "Missing fields"},
        ]


def test_agent_output_is_validated_before_it_reaches_the_student(tmp_path, clock):
    client = create_app({"MODE": "test", "DATA_DIR": tmp_path, "CLOCK": lambda: clock[0],
                         "TESTING": True, "PROACTIVE_AGENT": SloppyAgent()}).test_client()
    headers = csrf_headers(client)
    result = look_ahead(client, headers).json
    kept = result["anticipations"]
    assert {"Bad Id", "ant_cal", "ant_far"}.isdisjoint(a["id"] for a in kept)
    assert len({a["metric"] for a in kept}) == len(kept)  # one per baseline
    assert result["dropped"] >= 3

    plan = client.post(
        f"{ROUTE}/feedback",
        headers=headers,
        json={"session_id": result["session_id"], "feedback": agree(result)},
    ).json["plan"]
    assert plan["dropped"] == 3
    assert {"clash", "late"}.isdisjoint(i["id"] for i in plan["items"])
