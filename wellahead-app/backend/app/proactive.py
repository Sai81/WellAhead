"""Proactive journey ("Planning well ahead").

1. Read the next n days of busy/free time and the student's baselines.
2. Ask the agent which baselines could slip over that window, and why it thinks so.
3. Collect the student's view of each anticipation, then ask for a small mitigation plan.
4. Validate every agent output here before it reaches the student or the database.

The split matches reactive.py: the agent only proposes wording. Calendar reads, the per-day
load figures, safety routing, window bounds and busy-time checks stay in this module.

Shared helpers (`busy_by_day`, `free_gaps`, `validate_plan`, `safety_message`) are imported from
reactive.py rather than copied, so a mitigation item is checked exactly the way a recovery item
is. They belong in a module both journeys own; see the note at the bottom of this file.
"""

import datetime as dt
import json
import secrets
from statistics import mean
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import baselines
from .contracts import DateRange, Metric
from .db import transaction
from .google_connection import database
from .reactive import (
    ACTIVE_HOURS,
    ID,
    Clock,
    ReactiveError,
    busy_by_day,
    free_gaps,
    read_calendar,
    safety_message,
    unsafe_text,
    validate_plan,
)

# How far ahead the student can look. The forward window is also the mitigation window, so a
# suggestion always lands inside the days it was reasoned about.
MIN_DAYS, MAX_DAYS = 3, 14
# A day with at least this much booked time is treated as heavy.
HEAVY_MINUTES = 240
# Below this much open time inside ACTIVE_HOURS there is little room to add anything.
SQUEEZED_MINUTES = 90
# A commitment ending at or after this hour can eat into the night.
LATE_HOUR = 20
# A commitment starting before this hour can cut a morning short. A 9 AM start is ordinary for a
# student, so the comparison is strict: only earlier than this counts.
EARLY_HOUR = 9
# At most one anticipation per baseline, so the list stays as long as the metrics it covers.
MAX_ANTICIPATIONS = 4

NO_BASELINE_MESSAGE = (
    "There isn’t enough recorded history yet to say what your usual week looks like. Refresh "
    "your health data on the dashboard and try again in a few days."
)
NO_CALENDAR_MESSAGE = (
    "WellAhead reads your calendar’s busy and free times to look ahead, and it couldn’t read "
    "them. Check your Google connection, then try again."
)
STEADY_MESSAGE = (
    "Nothing in the next few days looks likely to push your routine off course. Check again "
    "when your calendar fills up."
)


# ---------------------------------------------------------------- request bodies


class LookAheadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n_days: int = Field(strict=True, ge=MIN_DAYS, le=MAX_DAYS)
    # False is the no-feedback baseline for the paired comparison, as `clarify` is for reactive.
    collect_feedback: bool = True
    # The "Your usual" window the student picked on the dashboard (7 or 14 days).
    reference_days: Literal[7, 14] = 14
    # Demo mode only: synthetic scenarios from fixtures.py.
    health_scenario: Literal["routine", "sparse"] = "routine"
    calendar_scenario: Literal["week_ahead", "busy", "empty", "denied"] = "week_ahead"


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anticipation_id: str = Field(max_length=64)
    option_id: str = Field(max_length=64)
    free_text: str | None = Field(default=None, max_length=280)


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(max_length=64)
    feedback: list[FeedbackIn] = Field(min_length=1, max_length=MAX_ANTICIPATIONS)


class ReviseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(max_length=64)
    item_id: str = Field(max_length=64)
    reason_id: Literal["commute", "too_tired", "other_plans"]


class StartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(max_length=64)


# WellAhead asks the same thing of every anticipation — is this right? — so the choices are fixed
# here rather than written by the agent. "unwell" routes to the same safety exit as the reactive
# journey's clarifying questions.
FEEDBACK_OPTIONS: list[dict[str, str]] = [
    {"id": "agree", "label": "That could happen"},
    {"id": "disagree", "label": "That won’t be a problem"},
    {"id": "covered", "label": "Already planned for it"},
    {"id": "unwell", "label": "I’m not feeling well right now"},
    {"id": "other", "label": "Something else"},
]
SKIP_OPTIONS = {"disagree", "covered"}


# ---------------------------------------------------------------- agent output schema


class Anticipation(BaseModel):
    """One baseline that could slip, with the reasoning the student is shown."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    metric: Metric
    dates: list[dt.date] = Field(min_length=1, max_length=MAX_DAYS)
    reasoning: str = Field(min_length=1, max_length=240)
    evidence_refs: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def unique_dates(self):
        if len(set(self.dates)) != len(self.dates):
            raise ValueError("List each date once.")
        return self


class ProactiveAgent(Protocol):
    """What the backend needs from the model. See proactive_agent.py.

    An agent may note who wrote a step in `context["written_by"]`. It is stored with the session.
    """

    def anticipations(self, context: dict[str, Any]) -> list[dict[str, Any]]: ...

    def mitigation_plan(self, context: dict[str, Any]) -> list[dict[str, Any]]: ...

    def revise_item(
        self, context: dict[str, Any], item: dict[str, Any], reason_id: str
    ) -> dict[str, Any]: ...


# ---------------------------------------------------------------- the shape of the week ahead


def day_load(upcoming: dict, tz: str) -> list[dict[str, Any]]:
    """Per-day figures the agent reasons over: how booked a day is and how much room is left.

    Open time counts only the part of ACTIVE_HOURS that isn't booked, so it says how much room
    there is to add something, not how much of the day is unscheduled.
    """
    if upcoming["days"] is None:
        return []
    zone = ZoneInfo(tz)
    rows = []
    for day in upcoming["days"]:
        date = dt.date.fromisoformat(day["date"])
        window_start = dt.datetime.combine(date, dt.time(ACTIVE_HOURS[0]), zone)
        window_end = dt.datetime.combine(date, dt.time(ACTIVE_HOURS[1]), zone)
        blocks = sorted(
            (dt.datetime.fromisoformat(b["start"]), dt.datetime.fromisoformat(b["end"]))
            for b in day["busy"]
        )
        open_minutes, longest_gap, cursor = 0, 0, window_start
        for start, end in [*blocks, (window_end, window_end)]:
            gap = (min(start, window_end) - cursor).total_seconds() / 60
            if gap > 0:
                open_minutes += int(gap)
                longest_gap = max(longest_gap, int(gap))
            cursor = max(cursor, end)
        rows.append(
            {
                "date": day["date"],
                "weekday": date.strftime("%A"),
                "busy_minutes": day["busy_minutes"],
                "first_start": blocks[0][0].isoformat() if blocks else None,
                "last_end": blocks[-1][1].isoformat() if blocks else None,
                "open_minutes": open_minutes,
                "longest_gap_minutes": longest_gap,
            }
        )
    return rows


def _hour(value: str | None) -> float | None:
    if value is None:
        return None
    return int(value[11:13]) + int(value[14:16]) / 60


def load_signals(load: list[dict[str, Any]]) -> dict[str, Any]:
    """Named patterns in the week ahead. Deterministic, so the agent cites rather than invents."""
    if not load:
        return {
            "heavy_days": [], "late_days": [], "early_days": [], "squeezed_days": [],
            "average_busy_minutes": None, "busier_than_average_days": [],
        }
    average = round(mean(day["busy_minutes"] for day in load))
    return {
        "heavy_days": [d["date"] for d in load if d["busy_minutes"] >= HEAVY_MINUTES],
        "late_days": [d["date"] for d in load if (_hour(d["last_end"]) or 0) >= LATE_HOUR],
        "early_days": [
            d["date"]
            for d in load
            if d["first_start"] and (_hour(d["first_start"]) or 24) < EARLY_HOUR
        ],
        # Booked solid enough that there is little room to fit anything new in.
        "squeezed_days": [d["date"] for d in load if d["open_minutes"] < SQUEEZED_MINUTES],
        "average_busy_minutes": average,
        "busier_than_average_days": [
            d["date"] for d in load if d["busy_minutes"] > max(average * 1.5, HEAVY_MINUTES / 2)
        ],
    }


def baseline_rows(reference: dict) -> list[dict[str, Any]]:
    """Every baseline, including the ones without enough history, each with an evidence id."""
    return [
        {
            "metric": item["metric"],
            "unit": item["unit"],
            "usual": item["usual"],
            "goal": item["goal"],
            # What the student is measured against: their goal when they set one, else their usual.
            "baseline": item["goal"] if item["goal"] is not None else item["usual"],
            "basis": "goal" if item["goal"] is not None else "usual",
            "usable_days": item["usable_days"],
            "required_days": item["required_days"],
            "source_status": item["source_status"],
            "evidence_id": f"base_{item['metric']}",
        }
        for item in reference["metrics"]
    ]


# ---------------------------------------------------------------- validation


def validate_anticipations(
    raw: list[dict], known_metrics: set[str], start: dt.date, end: dt.date
) -> tuple[list[dict], int]:
    """Keep anticipations that parse, read safely, name a usable baseline and stay in the window."""
    kept: list[dict] = []
    dropped, seen_ids, seen_metrics = 0, set(), set()
    for candidate in raw:
        try:
            item = Anticipation.model_validate(candidate)
        except ValidationError:
            dropped += 1
            continue
        in_window = all(start <= day < end for day in item.dates)
        if (
            item.id in seen_ids
            or item.metric in seen_metrics  # one anticipation per baseline
            or item.metric not in known_metrics
            or not in_window
            or unsafe_text(item.reasoning)
        ):
            dropped += 1
            continue
        seen_ids.add(item.id)
        seen_metrics.add(item.metric)
        kept.append(item.model_dump(mode="json"))
        if len(kept) == MAX_ANTICIPATIONS:
            break
    return kept, dropped


# ---------------------------------------------------------------- storage


def _save(user: str, now: dt.datetime, status: str, context: dict) -> str:
    session_id = secrets.token_urlsafe(16)
    with transaction(database(), write=True) as db:
        db.execute(
            "INSERT INTO proactive_sessions (id, user_id, created_at, status, context) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, user, now.isoformat(), status, json.dumps(context)),
        )
    return session_id


def _load(user: str, session_id: str, *, expect: str) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            "SELECT * FROM proactive_sessions WHERE id = ? AND user_id = ?", (session_id, user)
        ).fetchone()
    if not row:
        raise ReactiveError("not_found", "Start a new look ahead.", 404)
    if row["status"] != expect:
        raise ReactiveError("wrong_step", "This look ahead has already moved on.", 409)
    return {
        "context": json.loads(row["context"]),
        "plan": json.loads(row["plan"]) if row["plan"] else None,
    }


def _update(user: str, session_id: str, **fields) -> None:
    encoded = {
        key: json.dumps(value) if key in {"context", "feedback", "plan"} else value
        for key, value in fields.items()
    }
    assignments = ", ".join(f"{key} = ?" for key in encoded)
    with transaction(database(), write=True) as db:
        db.execute(
            f"UPDATE proactive_sessions SET {assignments} WHERE id = ? AND user_id = ?",
            (*encoded.values(), session_id, user),
        )


# ---------------------------------------------------------------- journey steps


def _intervals(calendar: dict) -> list[tuple[dt.datetime, dt.datetime]]:
    return [
        (dt.datetime.fromisoformat(b["start"]), dt.datetime.fromisoformat(b["end"]))
        for day in calendar["days"] or []
        for b in day["busy"]
    ]


def _source(context: dict, step: str) -> str:
    """Who wrote a step: "model", or "rules" when no model ran or its reply was unusable."""
    return context.get("written_by", {}).get(step, {}).get("source", "rules")


def read_baselines(user: str, clock: Clock, scenario: str, reference_days: int = 14) -> dict:
    return baselines.baseline_settings(
        user, clock.today, mode=clock.mode, scenario=scenario, reference_days=reference_days
    )


def _build_plan(context: dict, agent: ProactiveAgent) -> dict:
    window = context["window"]
    start = dt.date.fromisoformat(window["start_date"])
    end = dt.date.fromisoformat(window["end_date"])
    items, dropped = validate_plan(
        agent.mitigation_plan(context), context["upcoming_calendar"], start, end
    )
    return {
        "window": window,
        "calendar": context["upcoming_calendar"],
        "items": items,
        "dropped": dropped,
        "source": _source(context, "plan"),
    }


def look_ahead(user: str, body: LookAheadInput, clock: Clock, agent: ProactiveAgent) -> dict:
    n = body.n_days
    window = DateRange(start_date=clock.today, end_date=clock.today + dt.timedelta(days=n))
    reference = read_baselines(user, clock, body.health_scenario, body.reference_days)
    rows = baseline_rows(reference)
    result: dict[str, Any] = {
        "window": {"start_date": str(window.start_date), "end_date": str(window.end_date)},
        "reference": {"start_date": reference["start_date"], "end_date": reference["end_date"]},
        "baselines": rows,
    }

    usable = {row["metric"] for row in rows if row["baseline"] is not None}
    if not usable:
        return result | {"status": "insufficient_baselines", "message": NO_BASELINE_MESSAGE}

    calendar = read_calendar(
        user, window.start_date, window.end_date, clock.timezone, clock.today,
        clock.mode, body.calendar_scenario,
    )
    upcoming = busy_by_day(calendar, window.start_date, window.end_date, clock.timezone)
    result["upcoming_calendar"] = upcoming
    # The whole journey reasons from the forward calendar, so there is nothing to do without it.
    if upcoming["days"] is None:
        return result | {"status": "calendar_unavailable", "message": NO_CALENDAR_MESSAGE}

    load = day_load(upcoming, clock.timezone)
    context: dict[str, Any] = {
        "today": clock.today.isoformat(),
        "timezone": clock.timezone,
        "n_days": n,
        "collect_feedback": body.collect_feedback,
        "calendar_scenario": body.calendar_scenario,
        "window": result["window"],
        "baselines": rows,
        "usable_metrics": sorted(usable),
        "upcoming_calendar": upcoming,
        "day_load": load,
        "signals": load_signals(load),
        "free_gaps": free_gaps(upcoming, clock.timezone, clock.now),
        "feedback": [],
    }
    result["day_load"] = load
    result["signals"] = context["signals"]

    anticipations, dropped = validate_anticipations(
        agent.anticipations(context), usable, window.start_date, window.end_date
    )
    if not anticipations:
        return result | {"status": "steady", "message": STEADY_MESSAGE, "dropped": dropped}

    context["anticipations"] = anticipations
    result |= {
        "anticipations": anticipations,
        "anticipations_source": _source(context, "anticipations"),
        "dropped": dropped,
    }
    if body.collect_feedback:
        return result | {
            "status": "anticipations",
            "session_id": _save(user, clock.now, "anticipations", context),
            "feedback_options": FEEDBACK_OPTIONS,
        }

    # No feedback step (evaluation baseline): plan straight from the anticipations.
    context["planning_for"] = [a["id"] for a in anticipations]
    session_id = _save(user, clock.now, "planned", context)
    plan = _build_plan(context, agent)
    _update(user, session_id, context=context, plan=plan)
    return result | {"status": "plan", "session_id": session_id, "plan": plan}


def feedback(user: str, body: FeedbackInput, agent: ProactiveAgent) -> dict:
    stored = _load(user, body.session_id, expect="anticipations")
    context = stored["context"]
    anticipations = {a["id"]: a for a in context["anticipations"]}
    given = {f.anticipation_id: f for f in body.feedback}
    if set(given) != set(anticipations):
        raise ReactiveError("invalid_input", "Give your view on each one once.", 400)
    options = {option["id"] for option in FEEDBACK_OPTIONS}
    for reply in given.values():
        if reply.option_id not in options:
            raise ReactiveError("invalid_input", "Choose one of the listed answers.", 400)
        if reply.option_id == "other" and not (reply.free_text or "").strip():
            raise ReactiveError("invalid_input", "Add a few words for “Something else”.", 400)

    labels = {option["id"]: option["label"] for option in FEEDBACK_OPTIONS}
    collected = [
        {
            "anticipation_id": f.anticipation_id,
            "metric": anticipations[f.anticipation_id]["metric"],
            "reasoning": anticipations[f.anticipation_id]["reasoning"],
            "option_id": f.option_id,
            "option": labels[f.option_id],
            "free_text": (f.free_text or "").strip() or None,
        }
        for f in body.feedback
    ]
    # FeedbackIn carries the same option_id/free_text the reactive check-in reads, so the one
    # safety exit covers both journeys.
    message = safety_message(body.feedback)
    if message:
        _update(user, body.session_id, status="safety", feedback=collected)
        return {"status": "safety", "message": message}

    context["feedback"] = collected
    kept = [f["anticipation_id"] for f in collected if f["option_id"] not in SKIP_OPTIONS]
    if not kept:
        _update(user, body.session_id, status="safety", feedback=collected)
        return {
            "status": "dismissed",
            "message": "Nothing to plan around, then. Run another look ahead whenever you like.",
        }
    context["planning_for"] = kept
    plan = _build_plan(context, agent)
    _update(user, body.session_id, status="planned", context=context, feedback=collected, plan=plan)
    return {"status": "plan", "plan": plan}


def revise(user: str, body: ReviseInput, agent: ProactiveAgent) -> dict:
    stored = _load(user, body.session_id, expect="planned")
    context, plan = stored["context"], stored["plan"]
    current = next((i for i in plan["items"] if i["id"] == body.item_id), None)
    if current is None:
        raise ReactiveError("not_found", "That plan item no longer exists.", 404)
    others = [i for i in plan["items"] if i["id"] != body.item_id]
    context["plan_items"] = others
    raw = agent.revise_item(context, current, body.reason_id)
    start = dt.date.fromisoformat(plan["window"]["start_date"])
    end = dt.date.fromisoformat(plan["window"]["end_date"])
    blocked = {
        "days": (plan["calendar"]["days"] or [])
        + [
            {"date": i["date"], "busy": [{"start": i["start"], "end": i["end"]}], "busy_minutes": 0}
            for i in others
            if i["start"]
        ]
    }
    items, _ = validate_plan([raw | {"id": current["id"], "revised": True}], blocked, start, end)
    if not items:
        # Step (k) of the journey: this is where the schedule-feedback component takes over on the
        # same screen. Everything it needs is already stored on the session: the item the student
        # turned down, `upcoming_calendar`, `free_gaps` and the feedback they gave. Wiring it is a
        # route that loads the session and calls it in place of this error.
        raise ReactiveError("no_alternative", "No other time fits. Try a different reason.", 422)
    revised = items[0]
    plan["items"] = [revised if i["id"] == current["id"] else i for i in plan["items"]]
    _update(user, body.session_id, plan=plan)
    return {"item": revised}


def start(user: str, body: StartInput, clock: Clock) -> dict:
    stored = _load(user, body.session_id, expect="planned")
    context, plan = stored["context"], stored["plan"]
    start_date = dt.date.fromisoformat(plan["window"]["start_date"])
    end_date = dt.date.fromisoformat(plan["window"]["end_date"])
    # Calendars change. Check timed items against a fresh read before starting.
    fresh = busy_by_day(
        read_calendar(user, start_date, end_date, clock.timezone, clock.today, clock.mode,
                      context["calendar_scenario"]),
        start_date, end_date, clock.timezone,
    )
    busy = _intervals(fresh)
    clashes = [
        i["id"]
        for i in plan["items"]
        if i["start"]
        and any(
            dt.datetime.fromisoformat(i["start"]) < b_end
            and b_start < dt.datetime.fromisoformat(i["end"])
            for b_start, b_end in busy
        )
    ]
    if clashes:
        raise ReactiveError(
            "calendar_conflict",
            "Your calendar changed and a planned time is now busy. Mark it “Doesn’t fit” to "
            "pick another time.",
            409,
        )
    zone = ZoneInfo(clock.timezone)
    follow_up = dt.datetime.combine(end_date - dt.timedelta(days=1), dt.time(19), zone)
    _update(user, body.session_id, status="started", started_at=clock.now.isoformat())
    return {"status": "started", "follow_up_at": follow_up.isoformat()}


# Demo-mode scenarios live in fixtures.py, keyed by the names in `LookAheadInput`. `week_ahead` is
# the one this journey adds; the others are the reactive check-in's and are left as they were.
#
# Note for the refactor: `busy_by_day`, `free_gaps`, `validate_plan`, `PlanItem`, `unsafe_text`,
# `safety_message` and the safety constants are reactive.py's but belong to neither journey. Moving
# them into a shared module (and leaving re-exports in reactive.py) is a mechanical change once
# sreya-plan-feedback is merged, and would also give that component somewhere to live.
