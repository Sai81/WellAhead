"""Demo calendar booking together with the schedule feedback loop."""

import sqlite3

import pytest
from conftest import csrf_headers
from test_schedule_feedback import answer, ask, browser_with, pick, planned  # noqa: F401

from app import proactive, reactive
from app.db import MIGRATIONS, migrate

REACTIVE = "/api/v1/reactive"
PROACTIVE = "/api/v1/proactive"


def booked(path):
    with sqlite3.connect(path) as db:
        return dict(db.execute("SELECT item_id, starts_at FROM demo_calendar_events"))


def test_the_new_time_is_booked_and_later_loops_avoid_it(browser_with, tmp_path):  # noqa: F811
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    new = answer(client, headers, rnd["round_id"], pick(rnd["questions"])).json["alternatives"][0]
    started = client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    assert started.json["status"] == "started"
    events = booked(tmp_path / "test.db")
    assert new["id"] in events and items[0]["id"] not in events

    # A second plan's replacement time must not overlap anything already booked.
    session_id, items = planned(client, headers)
    timed = [i for i in items if i["start"]]
    rnd = ask(client, headers, session_id, [timed[0]["id"]]).json
    reply = answer(client, headers, rnd["round_id"], pick(rnd["questions"], why="booked"))
    again = client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    assert reply.status_code == 200
    assert again.json["status"] == "started", again.json


@pytest.mark.parametrize(
    ("journey", "endpoint", "settings", "module"),
    [
        ("reactive", "diagnose", {"clarify": False}, reactive),
        ("proactive", "look-ahead", {"collect_feedback": False}, proactive),
    ],
)
def test_timed_plan_can_be_retried_after_calendar_read_fails(
    demo, monkeypatch, journey, endpoint, settings, module,
):
    headers = csrf_headers(demo)
    route = f"/api/v1/{journey}"
    planned_response = demo.post(
        f"{route}/{endpoint}", headers=headers, json={"n_days": 7, **settings},
    ).json
    assert any(item["start"] for item in planned_response["plan"]["items"])
    session_id = planned_response["session_id"]
    db_path = demo.application.config["DATABASE"]
    real_read = module.read_calendar

    def unavailable(*args):
        return real_read(*args) | {"status": "unavailable", "busy": None,
                                   "error_code": "calendar_unavailable"}

    with monkeypatch.context() as patch:
        patch.setattr(module, "read_calendar", unavailable)
        response = demo.post(f"{route}/start", headers=headers, json={"session_id": session_id})
        assert response.status_code == 503
        assert response.json["error"]["code"] == "calendar_unavailable"

    with sqlite3.connect(db_path) as db:
        status, started = db.execute(
            f"SELECT status, started_at FROM {journey}_sessions WHERE id = ?", (session_id,),
        ).fetchone()
        assert (status, started) == ("planned", None)
    assert booked(db_path) == {}

    response = demo.post(f"{route}/start", headers=headers, json={"session_id": session_id})
    assert response.status_code == 200
    assert response.json["status"] == "started"
    assert booked(db_path)


def database_from_the_booking_branch(path):
    """Version 7 as that branch left it: users..proactive sessions, then its own 007."""
    with sqlite3.connect(path) as db:
        for file in sorted(MIGRATIONS.glob("00[1-6]_*.sql")):
            db.executescript(file.read_text())
        db.executescript((MIGRATIONS / "012_demo_calendar_events.sql").read_text()
                         .split("CREATE TABLE IF NOT EXISTS schedule_rounds")[0])
        db.execute("PRAGMA user_version = 7")


def tables(path):
    with sqlite3.connect(path) as db:
        return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_a_booking_branch_database_upgrades_to_the_same_tables(tmp_path):
    database_from_the_booking_branch(tmp_path / "old.db")
    migrate(tmp_path / "old.db")
    migrate(tmp_path / "new.db")
    assert tables(tmp_path / "old.db") == tables(tmp_path / "new.db")
    assert {"schedule_rounds", "demo_calendar_events"} <= tables(tmp_path / "new.db")
