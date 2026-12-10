"""The after-plan check-in: "How did your plan go?".

When a started plan reaches its check-in time, the student says how each item went: done,
skipped or did not fit. Missed items then get the behaviour-change follow-up in
checkin_coach.py.
"""

import datetime as dt
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import reactive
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


def _reactive_session(user: str, session_id: str) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            "SELECT status, plan, started_at FROM reactive_sessions WHERE id = ? AND user_id = ?",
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


def pending_checkins(user: str, clock: reactive.Clock) -> dict:
    """Started reactive plans with no outcomes yet. ``due`` is true once the follow-up time passed."""
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT id, plan FROM reactive_sessions WHERE user_id = ? AND status = 'started' "
            "AND id NOT IN (SELECT session_id FROM plan_feedback WHERE user_id = ? "
            "AND kind = 'outcome') ORDER BY started_at DESC",
            (user, user),
        ).fetchall()
    checkins = []
    for row in rows:
        plan = json.loads(row["plan"])
        follow_up = reactive.follow_up_time(plan, clock.timezone)
        checkins.append({
            "journey": "reactive",
            "session_id": row["id"],
            "follow_up_at": follow_up.isoformat(),
            "due": clock.now >= follow_up,
            "items": plan["items"],
        })
    return {"checkins": checkins}


# ---------------------------------------------------------------- 4. outcomes


def record_outcomes(user: str, body: OutcomesInput, now: dt.datetime) -> dict:
    if body.journey == "reactive":
        stored = _reactive_session(user, body.session_id)
        if stored["status"] != "started":
            raise CheckInError("wrong_step", "Start the plan before checking in on it.", 409)
        items = {i["id"]: i for i in stored["plan"]["items"]}
    else:
        # Proactive items are known from their accepted decisions.
        items = {k: v["item"] for k, v in _latest(user, body.session_id, "decision").items()
                 if v["value"] == "accepted"}
        if not items:
            raise CheckInError("not_found", "No accepted items to check in on.", 404)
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
    return {"status": "saved", "done": done, "total": len(body.outcomes)}
