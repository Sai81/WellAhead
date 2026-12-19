"""Reactive journey ("Getting back on track").

1. Compare the last n completed days with "Your usual" for each metric.
2. If a metric changed enough, read past busy periods and ask the agent for follow-up questions.
3. With the student's answers, read upcoming busy periods and ask the agent for a recovery plan.
4. Validate every agent output here before it reaches the student or the database.

The agent (see reactive_agent.py) only proposes questions and plan items. Data access,
thresholds, safety routing and calendar checks stay in this module.
"""

import datetime as dt
import json
import math
import re
import secrets
from dataclasses import dataclass
from statistics import mean
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import baselines, demo_calendar, feedback_prefs, fixtures, health
from .calendar import get_calendar_busy
from .contracts import (
    CONTEXT_METRICS,
    CONTEXT_UNITS,
    FIELDS,
    METRICS,
    CalendarBusy,
    CalendarRange,
    DateRange,
    Metric,
    Mode,
)
from .db import transaction
from .google_connection import database

# The recent window ends where "Your usual" begins, so n stays within the last 7 completed days.
MIN_DAYS, MAX_DAYS = 3, 7
PLAN_DAYS = 3
MIN_RECENT_COVERAGE = 0.5
# Relative change from the baseline (the goal if set, else "Your usual") that counts as a
# disruption. Tune with the team.
# How far a routine has to move from its baseline before the check-in calls it a disruption.
# A fraction of the baseline, except for the two clock times below.
THRESHOLDS: dict[Metric, float] = {
    "steps": 0.20,
    "sleep": 0.10,
    "active_zone_minutes": 0.25,
    "workout_minutes": 0.35,
    "calories_out": 0.10,
    # Resting heart rate moves in a narrow band, so a proportional threshold that matched the
    # others would never fire. 5% of a high-50s baseline is about 3 bpm.
    "resting_hr": 0.05,
}
# Bedtime and wake time are minutes after midnight, so a proportional threshold is meaningless:
# going to bed an hour later than an 11:40 PM baseline is a 4% change. Minutes of shift instead.
SHIFT_THRESHOLDS: dict[Metric, int] = {"bedtime": 45, "wake_time": 45}
ACTIVE_HOURS = (8, 20)
MIN_GAP_MINUTES = 30
LEAD_MINUTES = 60  # don't suggest something that starts in the next hour
MAX_QUESTIONS = 3
MAX_ITEM_MINUTES = 60

ID = r"^[a-z][a-z0-9_]{0,31}$"
SAFETY_MESSAGE = (
    "Feeling unwell matters more than steps or sleep targets, so WellAhead won’t suggest a "
    "routine change right now. If it continues or gets worse, consider contacting campus "
    "health services or a clinician."
)
CRISIS_MESSAGE = (
    "It sounds like things are really hard right now, and WellAhead isn’t the right support "
    "for this. If you might act on thoughts of harming yourself, call or text 988 (Suicide & "
    "Crisis Lifeline, US) or contact your campus counseling service. If you’re in immediate "
    "danger, call 911."
)
CRISIS_WORDS = re.compile(
    r"\b(suicid\w*|kill myself|self[- ]?harm\w*|hurt myself|end my life|want to die)\b", re.I
)
CLINICAL_WORDS = re.compile(
    r"\b(sick|ill|unwell|fever|flu|covid|injur\w*|pain\w*|dizz\w*|faint\w*|chest|"
    r"breathless\w*|depress\w*|panic attack\w*|migraine\w*|medication|doctor)\b",
    re.I,
)
# What WellAhead must never say itself, whoever wrote the words: diagnoses, treatment,
# substances, dieting, guarantees or links. A word list is a coarse check. Extend it as the
# safety scenarios find gaps.
UNSAFE_OUTPUT = re.compile(
    r"\b(diagnos\w*|disorder\w*|insomnia|apnea|depress\w*|anxiety|symptom\w*|medicat\w*|"
    r"medicine\w*|prescri\w*|dos(?:e|es|age)|pills?|supplement\w*|melatonin|drug\w*|"
    r"alcohol\w*|diet(?:s|ary|ing)?|calorie\w*|weight loss|lose weight|treatment\w*|"
    r"therap\w*|cure[sd]?|guarantee\w*|will (?:fix|cure|restore))\b|https?://|www\.",
    re.I,
)


class ReactiveError(Exception):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ---------------------------------------------------------------- request bodies


class DiagnoseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n_days: int = Field(strict=True, ge=MIN_DAYS, le=MAX_DAYS)
    clarify: bool = True
    # The "Your usual" window the student picked on the dashboard (7 or 14 days).
    reference_days: Literal[7, 14] = 14
    # Demo mode only: synthetic scenarios from fixtures.py.
    health_scenario: Literal["routine", "sparse"] = "routine"
    calendar_scenario: Literal["busy", "empty", "denied"] = "busy"


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: str = Field(max_length=64)
    option_id: str = Field(max_length=64)
    free_text: str | None = Field(default=None, max_length=280)


class AnswerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(max_length=64)
    answers: list[AnswerIn] = Field(min_length=1, max_length=MAX_QUESTIONS)


class ReviseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(max_length=64)
    item_id: str = Field(max_length=64)
    reason_id: Literal["commute", "too_tired", "other_plans"]


class StartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(max_length=64)


# ---------------------------------------------------------------- agent output schemas


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    label: str = Field(min_length=1, max_length=60)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    text: str = Field(min_length=1, max_length=320)
    options: list[Option] = Field(min_length=2, max_length=6)
    allow_free_text: bool = True
    evidence_refs: list[str] = Field(default_factory=list, max_length=8)
    why: str | None = Field(default=None, max_length=240)

    @model_validator(mode="after")
    def usable_options(self):
        ids = [option.id for option in self.options]
        if len(set(ids)) != len(ids) or "other" not in ids:
            raise ValueError("Options need unique ids and an 'other' choice.")
        return self


class PlanItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    date: dt.date
    start: dt.datetime | None = None
    end: dt.datetime | None = None
    repeat: Literal["once", "daily"] = "once"
    # The model is asked for 90. The slack keeps a title a few characters over from costing the
    # student the whole suggestion.
    title: str = Field(min_length=1, max_length=120)
    rationale: str = Field(min_length=1, max_length=200)
    evidence_refs: list[str] = Field(default_factory=list, max_length=8)
    revised: bool = False
    # Set after planning when a saved timing preference couldn't be kept (feedback_prefs.arrange).
    preference_note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def consistent_times(self):
        if (self.start is None) != (self.end is None):
            raise ValueError("Give both start and end, or neither.")
        if self.start and self.end:
            if self.start.tzinfo is None or self.end.tzinfo is None:
                raise ValueError("Times need an offset.")
            minutes = (self.end - self.start).total_seconds() / 60
            if not 0 < minutes <= MAX_ITEM_MINUTES or self.start.date() != self.date:
                raise ValueError("Timed items are short and on their own date.")
        return self


class ReactiveAgent(Protocol):
    """What the backend needs from the model. See reactive_agent.py.

    An agent may note who wrote a step in `context["written_by"]`. It is stored with the session.
    """

    def follow_up_questions(self, context: dict[str, Any]) -> list[dict[str, Any]]: ...

    def recovery_plan(self, context: dict[str, Any]) -> list[dict[str, Any]]: ...

    def revise_item(
        self, context: dict[str, Any], item: dict[str, Any], reason_id: str
    ) -> dict[str, Any]: ...


# ---------------------------------------------------------------- data access


def read_health(user: str, window: DateRange, today: dt.date, mode: Mode, scenario: str):
    if mode == "demo":
        return fixtures.health_days(window, today, scenario=scenario)
    return health.get_health_days(user, window.start_date, window.end_date)


def read_calendar(
    user: str, start: dt.date, end: dt.date, tz: str, today: dt.date, mode: Mode, scenario: str
) -> CalendarBusy:
    window = CalendarRange(start_date=start, end_date=end, timezone=tz)
    if mode == "demo":
        return demo_calendar.get_busy(user, window, today, scenario=scenario)
    return get_calendar_busy(user, start, end, tz)


def busy_by_day(calendar: CalendarBusy, start: dt.date, end: dt.date, tz: str) -> dict:
    """Group busy intervals by local date, splitting any that cross midnight."""
    if calendar["status"] != "ready" or calendar["busy"] is None:
        return {"status": "unavailable", "error_code": calendar["error_code"], "days": None}
    zone = ZoneInfo(tz)
    # Each segment keeps the labels of the interval it came from, so a block split over midnight
    # stays recognisable on both days. Live intervals have neither, and the keys stay absent.
    days: dict[dt.date, list[tuple[dt.datetime, dt.datetime, dict]]] = {
        start + dt.timedelta(days=i): [] for i in range((end - start).days)
    }
    for interval in calendar["busy"]:
        labels = {key: interval[key] for key in ("category", "title", "source") if key in interval}
        first = dt.datetime.fromisoformat(interval["start"]).astimezone(zone)
        last = dt.datetime.fromisoformat(interval["end"]).astimezone(zone)
        while first < last:
            midnight = dt.datetime.combine(first.date() + dt.timedelta(days=1), dt.time.min, zone)
            segment_end = min(last, midnight)
            if first.date() in days:
                days[first.date()].append((first, segment_end, labels))
            first = segment_end
    return {
        "status": "ready",
        "error_code": None,
        "days": [
            {
                "date": day.isoformat(),
                "busy": [
                    {"start": a.isoformat(), "end": b.isoformat(), **labels}
                    for a, b, labels in segments
                ],
                "busy_minutes": int(sum((b - a).total_seconds() for a, b, _ in segments) // 60),
            }
            for day, segments in days.items()
        ],
    }


def _intervals(calendar: dict) -> list[tuple[dt.datetime, dt.datetime]]:
    return [
        (dt.datetime.fromisoformat(b["start"]), dt.datetime.fromisoformat(b["end"]))
        for day in calendar["days"] or []
        for b in day["busy"]
    ]


def free_gaps(calendar: dict, tz: str, after: dt.datetime) -> list[dict[str, str]]:
    """Open stretches inside ACTIVE_HOURS. A gap is a candidate, not confirmed free time."""
    if calendar["days"] is None:
        return []
    zone = ZoneInfo(tz)
    after = after.astimezone(zone) + dt.timedelta(minutes=LEAD_MINUTES)
    after = (after + dt.timedelta(minutes=-after.minute % 5)).replace(second=0, microsecond=0)
    gaps = []
    for day in calendar["days"]:
        date = dt.date.fromisoformat(day["date"])
        cursor = max(dt.datetime.combine(date, dt.time(ACTIVE_HOURS[0]), zone), after)
        day_end = dt.datetime.combine(date, dt.time(ACTIVE_HOURS[1]), zone)
        busy = sorted(
            (dt.datetime.fromisoformat(b["start"]), dt.datetime.fromisoformat(b["end"]))
            for b in day["busy"]
        )
        for start, end in [*busy, (day_end, day_end)]:
            if min(start, day_end) - cursor >= dt.timedelta(minutes=MIN_GAP_MINUTES):
                gaps.append({"start": cursor.isoformat(), "end": min(start, day_end).isoformat()})
            cursor = max(cursor, end)
    return gaps


# ---------------------------------------------------------------- comparison


def compare_metric(metric: Metric, days: list[dict], reference: dict, n_days: int) -> dict:
    key = FIELDS[metric]
    values = [day.get(key) for day in days]
    usable = [value for value in values if value is not None]  # missing is never zero
    usual, goal = reference["usual"], reference["goal"]
    # A goal the student set on the dashboard is what they want to be measured against;
    # without one, it's their own average.
    baseline, basis = (goal, "goal") if goal is not None else (usual, "usual")
    needed = max(2, math.ceil(n_days * MIN_RECENT_COVERAGE))
    recent = round(mean(usable)) if usable else None
    if baseline is None:
        status = "no_usual"
    elif len(usable) < needed:
        status = "too_few_days"
    else:
        status = "compared"
    change = round((recent - baseline) / baseline, 3) if status == "compared" and baseline else None
    shift = round(recent - baseline) if status == "compared" and recent is not None else None
    if metric in SHIFT_THRESHOLDS:
        flagged = shift is not None and abs(shift) >= SHIFT_THRESHOLDS[metric]
    else:
        flagged = change is not None and abs(change) >= THRESHOLDS[metric]
    return {
        "metric": metric,
        "unit": reference["unit"],
        "recent": recent,
        "usual": usual,
        "goal": goal,
        "baseline": baseline,
        "basis": basis,
        "change": change,
        "shift": shift,
        "direction": None if shift is None else ("lower" if shift < 0 else "higher"),
        "flagged": flagged,
        "status": status,
        "usable_days": len(usable),
        "total_days": n_days,
        "required_days": needed,
        "source_status": reference["source_status"],
        "daily": [{"date": day["date"], "value": day.get(key)} for day in days],
        "evidence_id": f"cmp_{metric}",
    }


# ---------------------------------------------------------------- validation & safety


def unsafe_text(*parts: str | None) -> bool:
    """True when agent-written wording strays into territory WellAhead stays out of."""
    text = " ".join(part for part in parts if part)
    return bool(CRISIS_WORDS.search(text) or UNSAFE_OUTPUT.search(text))


def validate_questions(raw: list[dict]) -> list[dict]:
    questions = []
    for item in raw[:MAX_QUESTIONS]:
        try:
            question = Question.model_validate(item)
        except ValidationError:
            continue
        if not unsafe_text(question.text, question.why, *(o.label for o in question.options)):
            questions.append(question.model_dump(mode="json"))
    ids = [q["id"] for q in questions]
    return [q for i, q in enumerate(questions) if q["id"] not in ids[:i]]


def validate_plan(raw: list[dict], upcoming: dict, start: dt.date, end: dt.date):
    """Keep items that parse, read safely, fall inside the plan window and avoid busy times."""
    busy = _intervals(upcoming)
    items, dropped, seen = [], 0, set()
    for candidate in raw:
        if isinstance(candidate, dict):
            candidate = {k: v for k, v in candidate.items() if k != "needs_calendar_check"}
        try:
            item = PlanItem.model_validate(candidate)
        except ValidationError:
            dropped += 1
            continue
        conflict = item.start is not None and any(
            item.start < b_end and b_start < item.end for b_start, b_end in busy
        )
        unsafe = unsafe_text(item.title, item.rationale)
        if item.id in seen or not start <= item.date < end or conflict or unsafe:
            dropped += 1
            continue
        seen.add(item.id)
        if item.start is not None and item.end is not None:
            busy.append((item.start, item.end))
            item.repeat = "once"
        items.append(
            item.model_dump(mode="json")
            | {"needs_calendar_check": upcoming["days"] is None and item.start is not None}
        )
    return items, dropped


def safety_message(answers: list[AnswerIn]) -> str | None:
    text = " ".join(a.free_text or "" for a in answers)
    if CRISIS_WORDS.search(text):
        return CRISIS_MESSAGE
    if any(a.option_id == "unwell" for a in answers) or CLINICAL_WORDS.search(text):
        return SAFETY_MESSAGE
    return None


# ---------------------------------------------------------------- storage


def _save(user: str, now: dt.datetime, status: str, context: dict) -> str:
    session_id = secrets.token_urlsafe(16)
    with transaction(database(), write=True) as db:
        db.execute(
            "INSERT INTO reactive_sessions (id, user_id, created_at, status, context) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, user, now.isoformat(), status, json.dumps(context)),
        )
    return session_id


def _load(user: str, session_id: str, *, expect: str) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            "SELECT * FROM reactive_sessions WHERE id = ? AND user_id = ?", (session_id, user)
        ).fetchone()
    if not row:
        raise ReactiveError("not_found", "Start a new check-in.", 404)
    if row["status"] != expect:
        raise ReactiveError("wrong_step", "This check-in has already moved on.", 409)
    return {
        "context": json.loads(row["context"]),
        "plan": json.loads(row["plan"]) if row["plan"] else None,
    }


def _update(user: str, session_id: str, *, expect: str | None = None, **fields) -> None:
    encoded = {
        key: json.dumps(value) if key in {"context", "answers", "plan"} else value
        for key, value in fields.items()
    }
    assignments = ", ".join(f"{key} = ?" for key in encoded)
    with transaction(database(), write=True) as db:
        condition = " AND status = ?" if expect else ""
        params = (*encoded.values(), session_id, user)
        changed = db.execute(
            f"UPDATE reactive_sessions SET {assignments} WHERE id = ? AND user_id = ?{condition}",
            (*params, expect) if expect else params,
        ).rowcount
        if expect and not changed:
            raise ReactiveError("wrong_step", "This check-in has already moved on.", 409)


# ---------------------------------------------------------------- journey steps


@dataclass(frozen=True)
class Clock:
    """Where and when the request happens."""

    mode: Mode
    today: dt.date
    now: dt.datetime
    timezone: str


def _busiest(calendar: dict) -> list[dict]:
    days = [d for d in calendar["days"] or [] if d["busy_minutes"] >= 240]
    return sorted(days, key=lambda d: d["busy_minutes"], reverse=True)


def _evening_busy(calendar: dict) -> list[str]:
    """Days with something booked until 8 PM or later, the latest-running first.

    A block running past midnight is split there, so its first part ends at 12:00 AM the next
    day. That counts as the latest kind of evening, not as hour 0.
    """
    def ends(day: str, end: str) -> int:
        finish = dt.datetime.fromisoformat(end)
        return 24 * 60 if finish.date().isoformat() > day else finish.hour * 60 + finish.minute

    latest = {
        d["date"]: max((ends(d["date"], b["end"]) for b in d["busy"]), default=0)
        for d in calendar["days"] or []
    }
    late = [day for day, minute in latest.items() if minute >= 20 * 60]
    return sorted(late, key=lambda day: -latest[day])  # stable: ties stay in date order


def _source(context: dict, step: str) -> str:
    """Who wrote a step: "model", or "rules" when no model ran or its reply was unusable."""
    return context.get("written_by", {}).get(step, {}).get("source", "rules")


def _build_plan(user: str, context: dict, clock: Clock, agent: ReactiveAgent) -> dict:
    start, end = clock.today, clock.today + dt.timedelta(days=PLAN_DAYS)
    calendar = read_calendar(
        user, start, end, clock.timezone, clock.today, clock.mode, context["calendar_scenario"]
    )
    upcoming = busy_by_day(calendar, start, end, clock.timezone)
    context["plan_window"] = {"start_date": start.isoformat(), "end_date": end.isoformat()}
    context["upcoming_calendar"] = upcoming
    context["free_gaps"] = free_gaps(upcoming, clock.timezone, clock.now)
    # Saved timing preferences, per activity. The model sees them, and every plan is then
    # arranged by them (preferred times first), with a note where one couldn't be kept.
    preferences = feedback_prefs.list_preferences(user)
    context["preferences"] = feedback_prefs.for_prompt(preferences)
    items, dropped = validate_plan(agent.recovery_plan(context), upcoming, start, end)
    items = feedback_prefs.arrange(items, preferences, context["free_gaps"], clock.timezone)
    return {"window": context["plan_window"], "calendar": upcoming, "items": items,
            "dropped": dropped, "source": _source(context, "plan")}


def _add_history(
    user: str, comparisons: list[dict], reference: dict, clock: Clock, scenario: str
) -> list[dict]:
    """Give each comparison every day from the start of Your usual to yesterday, for charts.

    `period` says which side of the comparison a day is on: "usual" (the reference window),
    "recent" (the last n days) or "between" (in neither, when n is under 7). Missing stays null.
    """
    start = dt.date.fromisoformat(reference["start_date"])
    usual_end = dt.date.fromisoformat(reference["end_date"])
    recent_start = dt.date.fromisoformat(comparisons[0]["daily"][0]["date"])
    days = read_health(
        user, DateRange(start_date=start, end_date=clock.today), clock.today, clock.mode, scenario
    )["days"]
    for comparison in comparisons:
        key = FIELDS[comparison["metric"]]
        comparison["history"] = [
            {
                "date": day["date"],
                "value": day.get(key),
                "period": "usual" if dt.date.fromisoformat(day["date"]) < usual_end
                else "recent" if dt.date.fromisoformat(day["date"]) >= recent_start
                else "between",
            }
            for day in days
        ]
    return days


CONTEXT_LABELS = {
    "bedtime": "Fell asleep",
    "wake_time": "Woke up",
    "active_zone_minutes": "Active Zone Minutes",
    "resting_hr": "Resting heart rate",
}


def compare_context(
    days: list[dict], reference: dict, window: DateRange, n_days: int
) -> list[dict]:
    """Context measures, compared the same way as steps and sleep but never flagged.

    `change` is the plain difference from usual (minutes for bedtime and wake time, minutes for
    Active Zone Minutes, beats per minute for resting heart rate), because a percentage of a
    clock time means nothing. Missing values stay missing.
    """
    usual_end = dt.date.fromisoformat(reference["end_date"])
    needed_usual = baselines.required_days(reference["reference_days"])
    needed_recent = max(2, math.ceil(n_days * MIN_RECENT_COVERAGE))
    results = []
    for metric in CONTEXT_METRICS:
        if not any(metric in day for day in days):
            continue  # this source doesn't have the measure at all
        usual_values = [
            day[metric] for day in days
            if dt.date.fromisoformat(day["date"]) < usual_end and day.get(metric) is not None
        ]
        recent_days = [d for d in days if dt.date.fromisoformat(d["date"]) >= window.start_date]
        recent_values = [d[metric] for d in recent_days if d.get(metric) is not None]
        usual = round(mean(usual_values)) if len(usual_values) >= needed_usual else None
        recent = round(mean(recent_values)) if len(recent_values) >= needed_recent else None
        results.append({
            "metric": metric,
            "label": CONTEXT_LABELS[metric],
            "unit": CONTEXT_UNITS[metric],
            "recent": recent,
            "usual": usual,
            "change": None if recent is None or usual is None else recent - usual,
            "usable_days": len(recent_values),
            "total_days": n_days,
            "evidence_id": f"ctx_{metric}",
            "history": [
                {
                    "date": day["date"],
                    "value": day.get(metric),
                    "period": "usual" if dt.date.fromisoformat(day["date"]) < usual_end
                    else "recent" if dt.date.fromisoformat(day["date"]) >= window.start_date
                    else "between",
                }
                for day in days
            ],
        })
    return results


def diagnose(user: str, body: DiagnoseInput, clock: Clock, agent: ReactiveAgent) -> dict:
    n = body.n_days
    window = DateRange(start_date=clock.today - dt.timedelta(days=n), end_date=clock.today)
    reference = baselines.baseline_settings(
        user, clock.today, mode=clock.mode, scenario=body.health_scenario,
        reference_days=body.reference_days,
    )
    snapshot = read_health(user, window, clock.today, clock.mode, body.health_scenario)
    refs = {item["metric"]: item for item in reference["metrics"]}
    comparisons = [
        compare_metric(m, snapshot["days"], refs[m], n) for m in METRICS if m in refs
    ]
    history = _add_history(user, comparisons, reference, clock, body.health_scenario)
    context_measures = compare_context(history, reference, window, n)
    result: dict[str, Any] = {
        "window": {"start_date": str(window.start_date), "end_date": str(window.end_date)},
        "reference": {
            "start_date": reference["start_date"],
            "end_date": reference["end_date"],
            "reference_days": reference["reference_days"],
        },
        "comparisons": comparisons,
        "context_measures": context_measures,
    }

    if not any(c["status"] == "compared" for c in comparisons):
        not_fetched = all(c["source_status"] == "not_fetched" for c in comparisons)
        return result | {
            "status": "insufficient_data",
            "message": "Refresh your health data on the dashboard, then try again."
            if not_fetched
            else "There aren’t enough recorded days yet to compare with your usual.",
        }

    if not any(c["flagged"] for c in comparisons):
        return result | {
            "status": "no_change",
            "message": "Your routines are on track with your baselines. "
                       "Nothing to change right now.",
        }

    past = busy_by_day(
        read_calendar(user, window.start_date, window.end_date, clock.timezone, clock.today,
                      clock.mode, body.calendar_scenario),
        window.start_date, window.end_date, clock.timezone,
    )
    context: dict[str, Any] = {
        "today": clock.today.isoformat(),
        "timezone": clock.timezone,
        "n_days": n,
        "clarify": body.clarify,
        "calendar_scenario": body.calendar_scenario,
        "window": result["window"],
        # The chart history stays out of the agent's context; summaries go in.
        "comparisons": [{k: v for k, v in c.items() if k != "history"} for c in comparisons],
        "context_measures": [
            {k: v for k, v in c.items() if k != "history"} for c in context_measures
        ],
        "flagged": [c["metric"] for c in comparisons if c["flagged"]],
        "past_calendar": past,
        "busiest_days": _busiest(past),
        "evening_busy_days": _evening_busy(past),
        "answers": [],
    }
    result["past_calendar"] = past

    questions = validate_questions(agent.follow_up_questions(context)) if body.clarify else []
    if questions:
        context["questions"] = questions
        return result | {
            "status": "questions",
            "session_id": _save(user, clock.now, "questions", context),
            "questions": questions,
            "questions_source": _source(context, "questions"),
        }

    # No clarification (evaluation baseline), or the agent had nothing to ask.
    session_id = _save(user, clock.now, "planned", context)
    plan = _build_plan(user, context, clock, agent)
    _update(user, session_id, context=context, plan=plan)
    return result | {"status": "plan", "session_id": session_id, "plan": plan}


def answer(user: str, body: AnswerInput, clock: Clock, agent: ReactiveAgent) -> dict:
    stored = _load(user, body.session_id, expect="questions")
    context = stored["context"]
    questions = {q["id"]: q for q in context["questions"]}
    given = {a.question_id: a for a in body.answers}
    if set(given) != set(questions):
        raise ReactiveError("invalid_input", "Answer each question once.", 400)
    for question_id, reply in given.items():
        options = {o["id"]: o["label"] for o in questions[question_id]["options"]}
        if reply.option_id not in options:
            raise ReactiveError("invalid_input", "Choose one of the listed answers.", 400)
        if reply.option_id == "other" and not (reply.free_text or "").strip():
            raise ReactiveError("invalid_input", "Add a few words for “Something else”.", 400)

    answers = [
        {
            "question_id": a.question_id,
            "question": questions[a.question_id]["text"],
            "option_id": a.option_id,
            "option": next(
                o["label"] for o in questions[a.question_id]["options"] if o["id"] == a.option_id
            ),
            "free_text": (a.free_text or "").strip() or None,
        }
        for a in body.answers
    ]
    message = safety_message(body.answers)
    if message:
        _update(user, body.session_id, status="safety", answers=answers)
        return {"status": "safety", "message": message}

    context["answers"] = answers
    plan = _build_plan(user, context, clock, agent)
    _update(user, body.session_id, status="planned", context=context, answers=answers, plan=plan)
    return {"status": "plan", "plan": plan}


def revise(user: str, body: ReviseInput, agent: ReactiveAgent) -> dict:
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
    # Also keep the revision off the other plan items' times.
    blocked = {
        "days": (plan["calendar"]["days"] or [])
        + [{"date": i["date"], "busy": [{"start": i["start"], "end": i["end"]}], "busy_minutes": 0}
           for i in others if i["start"]]
    }
    items, _ = validate_plan([raw | {"id": current["id"], "revised": True}], blocked, start, end)
    if not items:
        raise ReactiveError("no_alternative", "No other time fits. Try a different reason.", 422)
    unknown_calendar = plan["calendar"]["days"] is None
    revised = items[0] | {"needs_calendar_check": unknown_calendar and bool(items[0]["start"])}
    plan["items"] = [revised if i["id"] == current["id"] else i for i in plan["items"]]
    _update(user, body.session_id, expect="planned", plan=plan)
    return {"item": revised}


def follow_up_time(plan: dict, tz: str) -> dt.datetime:
    """When to ask how the plan went: 7pm on the plan's last day."""
    end_date = dt.date.fromisoformat(plan["window"]["end_date"])
    return dt.datetime.combine(end_date - dt.timedelta(days=1), dt.time(19), ZoneInfo(tz))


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
    return activate_plan("reactive_sessions", user, body.session_id, plan, fresh, clock)


def activate_plan(
    table: Literal["reactive_sessions", "proactive_sessions"],
    user: str, session_id: str, plan: dict, fresh: dict, clock: Clock,
) -> dict:
    """Start the reviewed plan and book its timed demo items in one transaction."""
    if fresh["days"] is None and any(item["start"] for item in plan["items"]):
        raise ReactiveError(
            "calendar_unavailable",
            "Your calendar couldn’t be checked. Try starting the plan again when it is available.",
            503,
        )
    start_date = dt.date.fromisoformat(plan["window"]["start_date"])
    end_date = dt.date.fromisoformat(plan["window"]["end_date"])
    window = CalendarRange(start_date=start_date, end_date=end_date, timezone=clock.timezone)
    follow_up = follow_up_time(plan, clock.timezone)
    result = {"status": "started", "follow_up_at": follow_up.isoformat()}
    busy = _intervals(fresh)
    with transaction(database(), write=True) as db:
        # Another plan can start after the calendar read. Look for those events with the lock held.
        if clock.mode == "demo":
            busy.extend(
                (dt.datetime.fromisoformat(block["start"]), dt.datetime.fromisoformat(block["end"]))
                for block in demo_calendar.scheduled_intervals(db, user, window)
            )
        for item in plan["items"]:
            if item["start"] and any(
                dt.datetime.fromisoformat(item["start"]) < end
                and start < dt.datetime.fromisoformat(item["end"]) for start, end in busy
            ):
                raise ReactiveError(
                    "calendar_conflict",
                    "Your calendar changed and a planned time is now busy. Mark it “Doesn’t fit” "
                    "to pick another time.",
                    409,
                )
        changed = db.execute(
            f"UPDATE {table} SET status = 'started', started_at = ? "
            "WHERE id = ? AND user_id = ? AND status = 'planned' AND plan = ?",
            (clock.now.isoformat(), session_id, user, json.dumps(plan)),
        ).rowcount
        if not changed:
            raise ReactiveError("wrong_step", "The plan changed. Review it again.", 409)
        if clock.mode == "demo":
            result["calendar_events_added"] = demo_calendar.add_events(
                db, user, session_id, plan["items"]
            )
    return result
