"""Regression tests for the review of the feedback loop."""

import pytest
from conftest import csrf_headers
from test_checkin import planned as started_items
from test_schedule_feedback import answer, ask, browser_with, pick, planned  # noqa: F401

from app import feedback_prefs, schedule_feedback

REACTIVE = "/api/v1/reactive"


def reject(client, headers, session_id, item_id):
    rnd = ask(client, headers, session_id, [item_id]).json
    reply = answer(client, headers, rnd["round_id"],
                   pick(rnd["questions"], why="mood", when="other"))
    return reply.json["alternatives"][0]["id"]


def test_round_limit_replaces_the_rejected_time_and_counts_per_item(browser_with):  # noqa: F811
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    first, second = items[0]["id"], items[1]["id"]
    for _ in range(schedule_feedback.MAX_ROUNDS):
        first = reject(client, headers, session_id, first)

    # An item rejected for the first time still gets questions.
    other = ask(client, headers, session_id, [second]).json
    assert other["status"] == "questions"
    answer(client, headers, other["round_id"],
           pick(other["questions"], why="mood", when="other"))

    final = ask(client, headers, session_id, [first]).json
    assert final["status"] == "round_limit"
    assert final["items"][0]["replaces"] == first  # what the screen matches on
    # The stored plan changed too: asking about the item again finds it with no time.
    again = ask(client, headers, session_id, [first]).json
    assert again["items"][0]["start"] is None
    assert again["items"][0]["title"].count("at a time you choose") == 1


@pytest.mark.parametrize("note", ["I had chest pain", "I want to hurt myself"])
def test_checkin_note_is_screened(demo, note):
    headers = csrf_headers(demo)
    session_id, items = started_items(demo, headers)
    demo.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    body = {"session_id": session_id,
            "outcomes": [{"item_id": items[0]["id"], "outcome": "skipped", "note": note}]}
    reply = demo.post("/api/v1/feedback/outcomes", headers=headers, json=body).json
    assert reply["status"] == "safety" and reply["message"]
    reflect = demo.post("/api/v1/feedback/reflect", headers=headers, json={
        "session_id": session_id, "item_id": items[0]["id"],
        "barrier": "low_energy", "answer": "morning"})
    assert reflect.status_code == 409  # nothing was stored, so there is no coaching


@pytest.mark.parametrize(("text", "stance"), [
    ("I have more energy in the morning", "prefer"),
    ("I'm free in the morning", "prefer"),
    ("Mornings are open for me", "prefer"),
    ("I'm not busy in the morning", "prefer"),
    ("no classes in the morning", "prefer"),
    ("mornings work for me too", "prefer"),
    ("I'm not free in the morning", "avoid"),
    ("mornings aren't good", "avoid"),
    ("I have no time in the morning", "avoid"),
    ("I'm too busy in the morning", "avoid"),
    ("mornings are packed", "avoid"),
])
def test_availability_wording(text, stance):
    assert [(p["window"], p["stance"]) for p in feedback_prefs.detect(text)] == [("morning", stance)]
