"""The after-plan check-in: "How did the previous plan go?".

When a started plan (Back on track or Look ahead) reaches its check-in time, the student says
how each item went: Did it or Didn't do it. Missed items then get the behaviour-change
follow-up in checkin_coach.py. Each "Did it" also counts toward learning a "prefer"
preference for that activity (feedback_prefs.record_success).
"""

import datetime as dt
import json
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from . import feedback_prefs, reactive
from .db import transaction
from .google_connection import database

Journey = Literal["reactive", "proactive"]
Outcome = Literal["done", "skipped", "did_not_fit"]
MAX_ITEMS = 20


class CheckInError(Exception):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(max_length=64)
    outcome: Outcome
    note: str | None = Field(default=None, max_length=280)


class OutcomesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journey: Journey = "reactive"
    session_id: str = Field(max_length=64)
    outcomes: list[OutcomeIn] = Field(min_length=1, max_length=MAX_ITEMS)


# ---------------------------------------------------------------- storage helpers


TABLES = {"reactive": "reactive_sessions", "proactive": "proactive_sessions"}


def _session(user: str, journey: str, session_id: str) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            f"SELECT status, plan, started_at FROM {TABLES[journey]} WHERE id = ? AND user_id = ?",
            (session_id, user),
        ).fetchone()
    if not row:
        raise CheckInError("not_found", "That plan no longer exists.", 404)
    return {"status": row["status"], "plan": json.loads(row["plan"]) if row["plan"] else None,
            "started_at": row["started_at"]}


def _insert(user: str, now: dt.datetime, journey: str, session_id: str, rows: list[dict]) -> None:
    with transaction(database(), write=True) as db:
        db.executemany(
            "INSERT INTO plan_feedback (user_id, journey, session_id, item_id, kind, value, "
            "reason_id, note, item, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (user, journey, session_id, r["item_id"], r["kind"], r["value"],
                 r.get("reason_id"), r.get("note"), json.dumps(r["item"]), now.isoformat())
                for r in rows
            ],
        )


def _latest(user: str, session_id: str, kind: str) -> dict[str, dict]:
    """Current answer per item: the newest row wins."""
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT item_id, value, reason_id, note, item, created_at FROM plan_feedback "
            "WHERE user_id = ? AND session_id = ? AND kind = ? ORDER BY id",
            (user, session_id, kind),
        ).fetchall()
    return {r["item_id"]: {**dict(r), "item": json.loads(r["item"])} for r in rows}


def _clean(note: str | None) -> str | None:
    return (note or "").strip() or None


# ---------------------------------------------------------------- 3. check-ins


def _timing(user: str, item: dict, tz: str) -> dict | None:
    """Where a timed item sits, and which saved preference each "Does that come up a lot?"
    answer would change, so the screen can warn before saving."""
    if not item.get("start"):
        return None
    start = dt.datetime.fromisoformat(item["start"]).astimezone(ZoneInfo(tz))
    window = feedback_prefs.window_of(start)
    if not window:
        return None
    weekday = feedback_prefs.WEEKDAYS[start.weekday()]
    return {"window": window, "weekday": weekday, "conflicts": {
        "weekday": feedback_prefs.conflict(user, item["title"], window, weekday, "prefer_not"),
        "daily": feedback_prefs.conflict(user, item["title"], window, "every", "prefer_not"),
    }}


def pending_checkins(user: str, clock: reactive.Clock, journey: str | None = None) -> dict:
    """Started plans with no outcomes yet, newest first. ``due`` is true once the follow-up
    time passed. ``journey`` limits them to one screen's plans."""
    checkins = []
    for name, table in TABLES.items():
        if journey and journey != name:
            continue
        with transaction(database()) as db:
            rows = db.execute(
                f"SELECT id, plan, started_at FROM {table} WHERE user_id = ? AND status = 'started' "
                "AND id NOT IN (SELECT session_id FROM plan_feedback WHERE user_id = ? "
                "AND kind = 'outcome')",
                (user, user),
            ).fetchall()
        for row in rows:
            plan = json.loads(row["plan"])
            follow_up = reactive.follow_up_time(plan, clock.timezone)
            checkins.append({
                "journey": name,
                "session_id": row["id"],
                "started_at": row["started_at"],
                "follow_up_at": follow_up.isoformat(),
                "due": clock.now >= follow_up,
                "items": [{**i, "timing": _timing(user, i, clock.timezone)} for i in plan["items"]],
            })
    checkins.sort(key=lambda c: c["started_at"] or "", reverse=True)
    for c in checkins:
        c.pop("started_at")
    return {"checkins": checkins}


# ---------------------------------------------------------------- 4. outcomes


def record_outcomes(user: str, body: OutcomesInput, now: dt.datetime, tz: str) -> dict:
    stored = _session(user, body.journey, body.session_id)
    if stored["status"] != "started":
        raise CheckInError("wrong_step", "Start the plan before checking in on it.", 409)
    items = {i["id"]: i for i in stored["plan"]["items"]}
    if _latest(user, body.session_id, "outcome"):
        raise CheckInError("already_checked_in", "You already checked in on this plan.", 409)
    ids = [o.item_id for o in body.outcomes]
    if len(set(ids)) != len(ids) or not set(ids) <= items.keys():
        raise CheckInError("invalid_input", "Answer each plan item once.", 400)
    # Typed notes are screened like every other free-text answer. Nothing is stored for a
    # note that trips the check, so no coaching can follow from it.
    notes = [reactive.AnswerIn(question_id="note", option_id="note", free_text=o.note)
             for o in body.outcomes]
    message = reactive.safety_message(notes)
    if message:
        return {"status": "safety", "message": message}
    _insert(user, now, body.journey, body.session_id, [
        {"item_id": o.item_id, "kind": "outcome", "value": o.outcome, "note": _clean(o.note),
         "item": items[o.item_id]}
        for o in body.outcomes
    ])
    done = sum(o.outcome == "done" for o in body.outcomes)
    learned: list[dict] = []
    for o in body.outcomes:  # what worked: two plans with the same time -> "prefer"
        if o.outcome == "done":
            learned += feedback_prefs.record_success(user, body.session_id, items[o.item_id],
                                                     tz, now)
    return {"status": "saved", "done": done, "total": len(body.outcomes), "learned": learned}
