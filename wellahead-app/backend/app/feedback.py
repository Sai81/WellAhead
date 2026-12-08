"""Plan feedback: the last stage of both journeys.

After the reactive or proactive journey proposes plan items, this module:

1. Checks proposed times against the calendar (``check_times``): fits, conflict or unknown.
2. Saves the student's decision on each item (``record_decision``): accepted or rejected, and why.
3. Lists started plans that are ready for a follow-up check-in (``pending_checkins``).
4. Saves how each item went (``record_outcomes``): done, skipped or did not fit.
5. Summarises the feedback so later plans can learn from it (``summary``).

Calendar gaps are only candidates. "fits" means no known busy period overlaps the time, not
that the student is free; the UI still asks them to confirm.
"""

import datetime as dt
import json
from collections import Counter
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import reactive
from .db import transaction
from .google_connection import database

Journey = Literal["reactive", "proactive"]
Decision = Literal["accepted", "rejected"]
Outcome = Literal["done", "skipped", "did_not_fit"]
RejectReason = Literal["commute", "too_tired", "other_plans", "other"]
MAX_ITEMS = 20


class FeedbackError(Exception):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ---------------------------------------------------------------- request bodies


class ProposedTime(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=reactive.ID)
    start: dt.datetime | None = None
    end: dt.datetime | None = None

    @model_validator(mode="after")
    def consistent_times(self):
        if (self.start is None) != (self.end is None):
            raise ValueError("Give both start and end, or neither.")
        if self.start and self.end:
            if self.start.tzinfo is None or self.end.tzinfo is None:
                raise ValueError("Times need an offset.")
            if self.end <= self.start:
                raise ValueError("End must be after start.")
        return self


class CheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ProposedTime] = Field(min_length=1, max_length=MAX_ITEMS)
    # Demo mode only: synthetic calendar from fixtures.py.
    calendar_scenario: Literal["busy", "empty", "denied"] = "busy"


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journey: Journey
    session_id: str = Field(max_length=64)
    item_id: str = Field(max_length=64)
    decision: Decision
    reason_id: RejectReason | None = None
    note: str | None = Field(default=None, max_length=280)
    # The proactive journey has no session store yet, so it sends the item it proposed.
    item: reactive.PlanItem | None = None

    @model_validator(mode="after")
    def reason_only_for_rejections(self):
        if self.decision == "accepted" and self.reason_id:
            raise ValueError("Only a rejection has a reason.")
        if self.reason_id == "other" and not (self.note or "").strip():
            raise ValueError("Say a few words when the reason is 'other'.")
        return self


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


# ---------------------------------------------------------------- 1. calendar check


def _overlaps(start: dt.datetime, end: dt.datetime, busy: list[dict]) -> list[dict]:
    return [
        b for b in busy
        if start < dt.datetime.fromisoformat(b["end"]) and dt.datetime.fromisoformat(b["start"]) < end
    ]


def check_times(user: str, body: CheckInput, clock: reactive.Clock) -> dict:
    """Say whether each proposed time fits the calendar.

    status per item: "fits" (no known busy overlap), "conflict" (overlaps a busy period),
    "unknown" (calendar unavailable: ask the student to check) or "flexible" (no fixed time).
    """
    timed = [i for i in body.items if i.start]
    if not timed:
        return {"calendar_status": "not_needed", "results": [
            {"id": i.id, "status": "flexible", "conflicts": []} for i in body.items
        ]}
    zone = ZoneInfo(clock.timezone)
    first = min(i.start.astimezone(zone).date() for i in timed)
    last = max(i.end.astimezone(zone).date() for i in timed) + dt.timedelta(days=1)
    calendar = reactive.read_calendar(
        user, first, last, clock.timezone, clock.today, clock.mode, body.calendar_scenario
    )
    known = calendar["status"] == "ready" and calendar["busy"] is not None
    results = []
    for item in body.items:
        if item.start is None:
            results.append({"id": item.id, "status": "flexible", "conflicts": []})
        elif not known:
            results.append({"id": item.id, "status": "unknown", "conflicts": []})
        else:
            clashes = _overlaps(item.start, item.end, calendar["busy"])
            results.append({"id": item.id, "status": "conflict" if clashes else "fits",
                            "conflicts": clashes})
    return {"calendar_status": calendar["status"], "results": results}


# ---------------------------------------------------------------- storage helpers


def _reactive_session(user: str, session_id: str) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            "SELECT status, plan, started_at FROM reactive_sessions WHERE id = ? AND user_id = ?",
            (session_id, user),
        ).fetchone()
    if not row:
        raise FeedbackError("not_found", "That plan no longer exists.", 404)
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


# ---------------------------------------------------------------- 2. decisions


def record_decision(user: str, body: DecisionInput, now: dt.datetime) -> dict:
    if body.journey == "reactive":
        stored = _reactive_session(user, body.session_id)
        if stored["status"] not in {"planned", "started"} or not stored["plan"]:
            raise FeedbackError("wrong_step", "This check-in has no plan to review.", 409)
        item = next((i for i in stored["plan"]["items"] if i["id"] == body.item_id), None)
        if item is None:
            raise FeedbackError("not_found", "That plan item no longer exists.", 404)
    else:
        if body.item is None or body.item.id != body.item_id:
            raise FeedbackError("invalid_input", "Send the proposed item with its decision.", 400)
        item = body.item.model_dump(mode="json")
    _insert(user, now, body.journey, body.session_id, [{
        "item_id": body.item_id, "kind": "decision", "value": body.decision,
        "reason_id": body.reason_id, "note": _clean(body.note), "item": item,
    }])
    return {"item_id": body.item_id, "decision": body.decision, "reason_id": body.reason_id}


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
            raise FeedbackError("wrong_step", "Start the plan before checking in on it.", 409)
        items = {i["id"]: i for i in stored["plan"]["items"]}
    else:
        # Proactive items are known from their accepted decisions.
        items = {k: v["item"] for k, v in _latest(user, body.session_id, "decision").items()
                 if v["value"] == "accepted"}
        if not items:
            raise FeedbackError("not_found", "No accepted items to check in on.", 404)
    if _latest(user, body.session_id, "outcome"):
        raise FeedbackError("already_checked_in", "You already checked in on this plan.", 409)
    ids = [o.item_id for o in body.outcomes]
    if len(set(ids)) != len(ids) or not set(ids) <= items.keys():
        raise FeedbackError("invalid_input", "Answer each plan item once.", 400)
    _insert(user, now, body.journey, body.session_id, [
        {"item_id": o.item_id, "kind": "outcome", "value": o.outcome, "note": _clean(o.note),
         "item": items[o.item_id]}
        for o in body.outcomes
    ])
    done = sum(o.outcome == "done" for o in body.outcomes)
    return {"status": "saved", "done": done, "total": len(body.outcomes)}


# ---------------------------------------------------------------- 5. summary


def summary(user: str) -> dict:
    """Counts across all plans, using the latest answer for each item.

    Journeys can pass this to their agent, e.g. "lunchtime items are often rejected: other_plans".
    """
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT session_id, item_id, kind, value, reason_id FROM plan_feedback "
            "WHERE user_id = ? ORDER BY id",
            (user,),
        ).fetchall()
    latest = {(r["session_id"], r["item_id"], r["kind"]): r for r in rows}
    decisions = [r for r in latest.values() if r["kind"] == "decision"]
    outcomes = [r for r in latest.values() if r["kind"] == "outcome"]
    done = sum(r["value"] == "done" for r in outcomes)
    return {
        "decisions": dict(Counter(r["value"] for r in decisions)),
        "reject_reasons": dict(Counter(r["reason_id"] for r in decisions
                                       if r["value"] == "rejected" and r["reason_id"])),
        "outcomes": dict(Counter(r["value"] for r in outcomes)),
        "completion_rate": round(done / len(outcomes), 2) if outcomes else None,
    }
