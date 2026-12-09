"""Follow-up questions after a check-in, and the tailored suggestion they lead to.

Psychology (see docs/integration-contracts.md, "Plan feedback"):

- Opening line: self-compassion after a lapse. A missed item is information, not failure.
- Barrier question: COM-B (Michie et al., 2011). Each option is capability, opportunity or motivation.
- Reflection: motivational-interviewing style. Name the barrier without blame.
- Follow-up question: one Behaviour Change Technique (BCT Taxonomy v1, Michie et al., 2013)
  per barrier, so the fix comes from the student's own answer.
- Suggestion: an implementation intention ("If it's Tuesday at 12:30, then I'll ...",
  Gollwitzer & Sheeran, 2006) plus a coping plan for the same barrier (Sniehotta et al., 2005).

Everything here is a transparent rule, so each suggestion can name the technique behind it.
"""

import datetime as dt
import json
import re
import secrets
import sqlite3
from collections import Counter
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from . import feedback_prefs, reactive
from .db import transaction
from .feedback import FeedbackError, Journey, _latest
from .google_connection import database
from .time_windows import TIME_WINDOWS

# ---------------------------------------------------------------- question catalog

OPENING = (
    "Plans that meet a real week rarely go exactly as written. "
    "Let's look at what got in the way, so the next plan fits you better."
)

BARRIERS = {
    "schedule_clash": {
        "label": "Something else took that time",
        "com_b": "opportunity",
        "reflection": "Your time got claimed by something else. "
                      "That's a schedule problem, not a willpower one.",
        "question": "Does that time of day usually get taken?",
        "options": {"usually": "Usually", "one_off": "Just this once"},
        "technique": ("1.2", "Problem solving"),
    },
    "forgot": {
        "label": "It slipped my mind",
        "com_b": "capability",
        "reflection": "Forgetting is really common with a new habit. "
                      "It just doesn't have a trigger yet.",
        "question": "What do you already do every day that could be your reminder?",
        "options": {
            "leave_class": "Leave a class or meeting",
            "finish_lunch": "Finish lunch",
            "get_home": "Get home",
            "get_ready_for_bed": "Start getting ready for bed",
        },
        "technique": ("7.1", "Prompts/cues"),
    },
    "low_energy": {
        "label": "I was too tired",
        "com_b": "capability",
        "reflection": "Low energy is real information. Matching the plan to when you "
                      "have energy usually works better than pushing through.",
        "question": "When do you usually have the most energy?",
        "options": {"morning": "Morning", "midday": "Midday", "afternoon": "Afternoon",
                    "evening": "Evening"},
        "technique": ("8.7", "Graded tasks"),
    },
    "low_motivation": {
        "label": "I wasn't feeling it",
        "com_b": "motivation",
        "reflection": "Some days it just doesn't feel worth it. That's normal, "
                      "and it's your call what matters this week.",
        "question": "Which of these would make it easier to want to do?",
        "options": {
            "shorter": "Make it shorter",
            "enjoyable": "Pair it with something I enjoy",
            "with_someone": "Do it with someone",
            "not_priority": "It's not a priority right now",
        },
        "technique": ("1.2", "Problem solving"),
    },
    "place": {
        "label": "The place or weather didn't work",
        "com_b": "opportunity",
        "reflection": "Where you are shapes what's easy. Let's make the setting work for you.",
        "question": "What would work better?",
        "options": {"indoors": "An indoor version", "closer": "Somewhere closer"},
        "technique": ("12.1", "Restructuring the physical environment"),
    },
}

DONE = {
    "reflection": "You followed through. That's worth noticing.",
    "question": "How should it go next time?",
    "options": {"keep": "Keep it the same", "longer": "Make it a bit longer",
                "easier": "Make it a bit easier"},
    "technique": ("8.7", "Graded tasks"),
}

# Answers that change the technique named on the suggestion.
TECHNIQUE_BY_ANSWER = {
    ("low_motivation", "shorter"): ("8.7", "Graded tasks"),
    ("low_motivation", "with_someone"): ("3.1", "Social support (unspecified)"),
    ("done", "keep"): ("1.5", "Review behaviour goal(s)"),
}

CUES = {
    "leave_class": "When I leave my class or meeting",
    "finish_lunch": "When I finish lunch",
    "get_home": "When I get home",
    "get_ready_for_bed": "When I start getting ready for bed",
}

WINDOWS = TIME_WINDOWS
SLOT_STEP_MINUTES = 15
MIN_MINUTES = 5


def catalog() -> dict:
    """What the check-in asks. The frontend renders this, so wording lives in one place."""
    return {
        "opening": OPENING,
        "barriers": [
            {"id": key, "label": b["label"], "com_b": b["com_b"], "reflection": b["reflection"],
             "question": b["question"],
             "options": [{"id": k, "label": v} for k, v in b["options"].items()]}
            for key, b in BARRIERS.items()
        ],
        "done": {"reflection": DONE["reflection"], "question": DONE["question"],
                 "options": [{"id": k, "label": v} for k, v in DONE["options"].items()]},
    }


class ReflectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journey: Journey = "reactive"
    session_id: str = Field(max_length=64)
    item_id: str = Field(max_length=64)
    barrier: str = Field(max_length=32)  # a BARRIERS key, or "done" for a done item
    answer: str = Field(max_length=32)
    calendar_scenario: str = "busy"  # demo mode only


class SuggestionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str = Field(pattern=r"^(kept|dismissed)$")


# ---------------------------------------------------------------- suggestion rules


def _minutes(item: dict) -> int:
    if item.get("start") and item.get("end"):
        span = dt.datetime.fromisoformat(item["end"]) - dt.datetime.fromisoformat(item["start"])
        return max(MIN_MINUTES, round(span.total_seconds() / 60))
    found = re.search(r"(\d+)[- ]?min", item["title"])
    return int(found.group(1)) if found else 15


def _round5(minutes: float) -> int:
    return max(MIN_MINUTES, min(reactive.MAX_ITEM_MINUTES, int(round(minutes / 5) * 5)))


def _with_minutes(title: str, minutes: int) -> str:
    if re.search(r"\d+[- ]?minute", title):
        return re.sub(r"\d+([- ]?)minute", rf"{minutes}\g<1>minute", title, count=1)
    if re.search(r"\d+[- ]?min\b", title):
        return re.sub(r"\d+([- ]?)min\b", rf"{minutes}\g<1>min", title, count=1)
    return f"{title} ({minutes} min)"


def _window_of(moment: dt.datetime) -> str | None:
    return next((name for name, (lo, hi) in WINDOWS.items() if lo <= moment.hour < hi), None)


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _find_slot(
    gaps: list[dict], days: list[dt.date], zone: ZoneInfo, minutes: int,
    windows: set[str], prefer: dt.time | None,
) -> dt.datetime | None:
    """Earliest day with a free slot in an allowed window, closest to the preferred time."""
    span = dt.timedelta(minutes=minutes)
    free = [(dt.datetime.fromisoformat(g["start"]), dt.datetime.fromisoformat(g["end"]))
            for g in gaps]
    for day in days:
        candidates = []
        for name in windows:
            lo, hi = WINDOWS[name]
            cursor = dt.datetime.combine(day, dt.time(lo), zone)
            while cursor + span <= dt.datetime.combine(day, dt.time(hi), zone):
                if any(start <= cursor and cursor + span <= end for start, end in free):
                    candidates.append(cursor)
                cursor += dt.timedelta(minutes=SLOT_STEP_MINUTES)
        if candidates:
            if prefer is None:
                return min(candidates)
            target = dt.datetime.combine(day, prefer, zone)
            return min(candidates, key=lambda c: (abs((c - target).total_seconds()), c))
    return None


def _plan_next(user: str, item: dict, minutes: int, windows: set[str], prefer: dt.time | None,
               clock: reactive.Clock, scenario: str) -> tuple[dt.datetime | None, str]:
    """Pick a time in the next few days. Returns (start, fit)."""
    if not item.get("start"):
        return None, "flexible"
    zone = ZoneInfo(clock.timezone)
    first = clock.today + dt.timedelta(days=1)
    last = first + dt.timedelta(days=reactive.PLAN_DAYS)
    days = [first + dt.timedelta(days=n) for n in range(reactive.PLAN_DAYS)]
    calendar = reactive.read_calendar(user, first, last, clock.timezone, clock.today,
                                      clock.mode, scenario)
    if calendar["status"] != "ready" or calendar["busy"] is None:
        # Unknown calendar: still suggest a time, and say it needs checking.
        open_day = {"days": [{"date": d.isoformat(), "busy": []} for d in days]}
        gaps = reactive.free_gaps(open_day, clock.timezone, clock.now)
        return _find_slot(gaps, days, zone, minutes, windows, prefer), "unknown"
    by_day = reactive.busy_by_day(calendar, first, last, clock.timezone)
    gaps = reactive.free_gaps(by_day, clock.timezone, clock.now)
    start = _find_slot(gaps, days, zone, minutes, windows, prefer)
    return start, ("fits" if start else "no_slot")


def suggest(user: str, item: dict, barrier: str, answer: str, clock: reactive.Clock,
            scenario: str) -> dict | None:
    """The next version of the item, shaped by the student's two answers. None = drop it."""
    if (barrier, answer) == ("low_motivation", "not_priority"):
        return None
    zone = ZoneInfo(clock.timezone)
    original = dt.datetime.fromisoformat(item["start"]).astimezone(zone) if item.get(
        "start") else None
    minutes = _minutes(item)
    title = item["title"]
    windows, prefer = set(WINDOWS), original.time() if original else None
    backup = None
    cue = None

    avoid = feedback_prefs.avoided(user)
    if windows - avoid:
        windows -= avoid  # saved "avoid" preferences, unless they would rule out every time

    if barrier == "schedule_clash":
        if answer == "usually" and original:
            windows -= {_window_of(original)}  # stay as close as possible to the old time
        backup = (f"If that time gets taken again, I'll do a {_round5(minutes / 2)}-minute "
                  "version later that day.")
    elif barrier == "forgot":
        cue = CUES[answer]
        backup = "If I miss the moment, I'll do it at my next break."
    elif barrier == "low_energy":
        windows, prefer = {answer}, None  # the student just named this time: it wins
        minutes = _round5(minutes / 2)
        title = _with_minutes(title, minutes)
        backup = "If I'm still tired, I'll do just 5 minutes and stop there."
    elif barrier == "low_motivation":
        if answer == "shorter":
            minutes = _round5(minutes / 2)
            title = _with_minutes(title, minutes)
        elif answer == "enjoyable":
            title = f"{title} with music or a podcast you like"
        elif answer == "with_someone":
            title = f"{title} with a friend"
        backup = "If I'm not feeling it, I'll start anyway and allow myself to stop after 5 minutes."
    elif barrier == "place":
        title = f"Indoor {_lower_first(title)}" if answer == "indoors" else (
            f"{title} near where you already are")
        backup = "If that doesn't work either, I'll do 5 minutes wherever I am."
    elif barrier == "done":
        if answer == "longer":
            minutes = _round5(minutes + 5)
            title = _with_minutes(title, minutes)
        elif answer == "easier":
            minutes = _round5(minutes - 5)
            title = _with_minutes(title, minutes)

    start, fit = _plan_next(user, item, minutes, windows, prefer, clock, scenario)
    end = start + dt.timedelta(minutes=minutes) if start else None
    action = f"I'll start my {_lower_first(title)}"
    if cue:
        if_then = f"{cue}, {action}."
    elif start:
        if_then = f"If it's {start:%A} at {start.strftime('%I:%M %p').lstrip('0')}, then {action}."
    else:
        if_then = f"I'll pick a time that works and then {action[5:]}."
    return {
        "title": title[:90],
        "date": (start.date() if start else clock.today + dt.timedelta(days=1)).isoformat(),
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "minutes": minutes,
        "if_then": if_then,
        "backup": backup,
        "fit": fit,
    }


# ---------------------------------------------------------------- storage


def reflect(user: str, body: ReflectInput, clock: reactive.Clock) -> dict:
    outcomes = _latest(user, body.session_id, "outcome")
    if body.item_id not in outcomes:
        raise FeedbackError("wrong_step", "Check in on this item before reflecting on it.", 409)
    outcome = outcomes[body.item_id]["value"]
    item = outcomes[body.item_id]["item"]
    if outcome == "done":
        if body.barrier != "done" or body.answer not in DONE["options"]:
            raise FeedbackError("invalid_input", "Pick one of the options.", 400)
        spec, com_b = DONE, None
    else:
        spec = BARRIERS.get(body.barrier)
        if spec is None or body.answer not in spec["options"]:
            raise FeedbackError("invalid_input", "Pick one of the options.", 400)
        com_b = spec["com_b"]
    code, name = TECHNIQUE_BY_ANSWER.get((body.barrier, body.answer), spec["technique"])
    if (body.barrier, body.answer) == ("low_motivation", "not_priority"):
        code, name = None, None
    suggestion = suggest(user, item, body.barrier, body.answer, clock, body.calendar_scenario)
    reflection_id = secrets.token_urlsafe(12)
    try:
        with transaction(database(), write=True) as db:
            db.execute(
                "INSERT INTO plan_reflections (id, user_id, journey, session_id, item_id, outcome, "
                "barrier, answer, com_b, technique, suggestion, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (reflection_id, user, body.journey, body.session_id, body.item_id, outcome,
                 body.barrier, body.answer, com_b, code,
                 json.dumps(suggestion) if suggestion else None, clock.now.isoformat()),
            )
    except sqlite3.IntegrityError as error:  # UNIQUE (user, session, item)
        raise FeedbackError("already_reflected", "You already answered for this item.",
                            409) from error
    if suggestion is None:
        message = ("That's fair. Your plan should follow your priorities, "
                   "so I'll leave this one out.")
    else:
        message = spec["reflection"]
    return {
        "reflection_id": reflection_id,
        "item_id": body.item_id,
        "com_b": com_b,
        "technique": {"code": code, "name": name} if code else None,
        "message": message,
        "suggestion": suggestion,
    }


def decide_suggestion(user: str, reflection_id: str, body: SuggestionDecision,
                      now: dt.datetime) -> dict:
    with transaction(database(), write=True) as db:
        row = db.execute(
            "SELECT suggestion FROM plan_reflections WHERE id = ? AND user_id = ?",
            (reflection_id, user),
        ).fetchone()
        if not row or row["suggestion"] is None:
            raise FeedbackError("not_found", "That suggestion no longer exists.", 404)
        db.execute(
            "UPDATE plan_reflections SET decision = ?, decided_at = ? WHERE id = ?",
            (body.decision, now.isoformat(), reflection_id),
        )
    return {"reflection_id": reflection_id, "decision": body.decision}


def kept_suggestions(user: str) -> dict:
    """Suggestions the student kept, newest first. The next plan (reactive or proactive) can
    start from these instead of from scratch."""
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT id, item_id, barrier, answer, com_b, technique, suggestion, decided_at "
            "FROM plan_reflections WHERE user_id = ? AND decision = 'kept' "
            "ORDER BY decided_at DESC",
            (user,),
        ).fetchall()
    return {"kept": [{**dict(r), "suggestion": json.loads(r["suggestion"])} for r in rows]}


def barrier_summary(user: str) -> dict:
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT barrier, com_b, decision FROM plan_reflections WHERE user_id = ?", (user,)
        ).fetchall()
    missed = [r for r in rows if r["barrier"] != "done"]
    return {
        "barriers": dict(Counter(r["barrier"] for r in missed)),
        "com_b": dict(Counter(r["com_b"] for r in missed)),
        "suggestions_kept": sum(r["decision"] == "kept" for r in rows),
        "suggestions_dismissed": sum(r["decision"] == "dismissed" for r in rows),
    }
