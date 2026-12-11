"""The schedule feedback loop: plan times the student says aren't feasible -> why -> new times.

Works on either journey's stored plan: `journey` picks reactive_sessions or proactive_sessions.

a) The student marks plan items "Doesn't fit". The first schedule feedback prompt gets those
   items and the calendar for the rest of the plan window, and the model writes multiple-choice
   questions asking why the times aren't feasible.
b) Questions are phrased with COM-B: every answer option names one barrier and is tagged
   capability, opportunity or motivation (Michie et al., 2011).
c) The student's answers, the same items and the calendar go into the second schedule feedback
   prompt.
d) The model proposes one alternative per item that addresses the barrier the student named.
e) The student marks each alternative feasible or not and presses Continue. All feasible ends
   the journey (the plan starts). Anything not feasible starts the next round at a).

Every model step has a rule-based path for when the model is off (WELLAHEAD_ASSISTANT unset),
unreachable, declines or replies with nothing usable, and every reply is checked here before
the student sees it. After MAX_ROUNDS the remaining items become "at a time you choose".
"""

import datetime as dt
import json
import re
import secrets
from typing import Any, Literal
from zoneinfo import ZoneInfo

from flask import current_app
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import feedback_prefs, proactive, reactive
from .db import transaction
from .google_connection import database
from .llm import ModelError
from .reactive_agent import SYSTEM, _object
from .time_windows import TIME_WINDOWS

Journey = Literal["reactive", "proactive"]
MAX_ROUNDS = 3
MAX_QUESTIONS_PER_ITEM = 2
COM_B = ("capability", "opportunity", "motivation")
ID = r"^[a-z][a-z0-9_]{0,39}$"

class LoopError(Exception):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ---------------------------------------------------------------- COM-B rule options

WHY_OPTIONS = [
    {"id": "booked", "label": "Something else is booked then", "com_b": "opportunity"},
    {"id": "travel", "label": "I'm commuting or travelling then", "com_b": "opportunity"},
    {"id": "place", "label": "The place or weather won't suit it", "com_b": "opportunity"},
    {"id": "tired", "label": "I'll be too tired then", "com_b": "capability"},
    {"id": "forget", "label": "I'd probably forget at that time", "com_b": "capability"},
    {"id": "mood", "label": "I won't feel like it then", "com_b": "motivation"},
    {"id": "other", "label": "Something else", "com_b": "other"},
]
WHEN_OPTIONS = [
    {"id": "morning", "label": "Morning", "com_b": "opportunity"},
    {"id": "midday", "label": "Midday", "com_b": "opportunity"},
    {"id": "afternoon", "label": "Afternoon", "com_b": "opportunity"},
    {"id": "evening", "label": "Evening", "com_b": "opportunity"},
    {"id": "another_day", "label": "A different day", "com_b": "opportunity"},
    {"id": "any", "label": "Any free time", "com_b": "opportunity"},
]

# Typed reasons, read by the rules when there is no model. First match wins.
KEYWORDS = [
    ("tired", r"\b(tired|exhausted|drained|sleepy|no energy|low energy|worn out)\b"),
    ("forget", r"\b(forget\w*|forgot\w*|remember\w*|slip(s|ped)? my mind)\b"),
    ("travel", r"\b(commut\w*|travel\w*|bus|train|subway|driv\w*|on the way)\b"),
    ("place", r"\b(rain\w*|cold|hot|weather|snow\w*|dark|outside|nowhere|no space)\b"),
    ("mood", r"\b(don'?t feel like|not in the mood|unmotivated|lazy|boring|hate|don'?t want|"
             r"don'?t like)\b"),
    ("booked", r"\b(class|lecture|lab|meeting|work|shift|exam|busy|appointment|practice|"
               r"seminar|plans?)\b"),
]
REASON_COM_B = {"booked": "opportunity", "travel": "opportunity", "place": "opportunity",
                "tired": "capability", "forget": "capability", "mood": "motivation"}


def classify(text: str) -> str | None:
    """The likely barrier in a typed reason, for the rules. None when nothing matches."""
    lowered = text.lower().replace("’", "'")
    return next((reason for reason, pattern in KEYWORDS if re.search(pattern, lowered)), None)


# What each barrier means for the next time, in plain words (used in the rule-based "because").
BECAUSE = {
    "booked": "Your time was already taken, so this moves to a gap your calendar shows as free.",
    "travel": "That's travel time, so this moves well away from it.",
    "place": "The setting didn't suit it, so this is an indoor version.",
    "tired": "Energy matters, so this is shorter and at a time that suits you better.",
    "forget": "A steadier time is easier to remember, so this keeps the same part of the day.",
    "mood": "A smaller version is easier to start, so this one is shorter.",
    "other": "This moves to a different free time based on what you said.",
}

# ---------------------------------------------------------------- prompts and reply shapes

QUESTIONS_SCHEMA = """{
  "questions": [
    {
      "id": "why_walk_1",                    // lowercase letters, digits, underscores
      "item_id": "walk_1",                   // one of the infeasible items
      "kind": "why" | "when",
      "text": "...",                         // at most 200 characters
      "options": [{"id": "tired", "label": "I'll be too tired then", "com_b": "capability"}, ...,
                  {"id": "other", "label": "Something else", "com_b": "other"}],
      "allow_free_text": true
    }
  ]
}"""

ALTERNATIVES_SCHEMA = """{
  "alternatives": [
    {
      "replaces": "walk_1",                  // the infeasible item this replaces
      "date": "YYYY-MM-DD",
      "start": "YYYY-MM-DDTHH:MM:SS±HH:MM",  // inside one of free_gaps, or null
      "end":   "YYYY-MM-DDTHH:MM:SS±HH:MM",  // at most 60 minutes after start, or null
      "title": "...",                        // at most 90 characters
      "because": "...",                      // at most 200 characters
      "com_b": "capability" | "opportunity" | "motivation"
    }
  ]
}"""

_TEXT = {"type": "string"}
_TIME = {"anyOf": [{"type": "string", "format": "date-time"}, {"type": "null"}]}
QUESTIONS_FORMAT = _object(questions={"type": "array", "items": _object(
    id=_TEXT, item_id=_TEXT, kind={"type": "string", "enum": ["why", "when"]}, text=_TEXT,
    options={"type": "array", "items": _object(
        id=_TEXT, label=_TEXT,
        com_b={"type": "string", "enum": [*COM_B, "other"]})},
    allow_free_text={"type": "boolean"},
)})
ALTERNATIVES_FORMAT = _object(alternatives={"type": "array", "items": _object(
    replaces=_TEXT, date={"type": "string", "format": "date"}, start=_TIME, end=_TIME,
    title=_TEXT, because=_TEXT, com_b={"type": "string", "enum": list(COM_B)},
)})


def first_schedule_prompt(context: dict[str, Any]) -> str:
    """Prompt a): schedules that aren't feasible + next n days of calendar -> why questions."""
    data = {key: context[key] for key in (
        "today", "timezone", "plan_window", "infeasible", "rejected_times", "upcoming_calendar",
        "preferences")}
    return f"""A university student reviewed their short activity plan and marked some times as
not feasible. Ask why, so the next suggestion fits their real week.

How to write the questions:
- For each infeasible item, write exactly one "why" question about that item, naming it by
  title and time ("What makes Tuesday at 12:00 tricky for the 15-minute walk?"). You may add one
  "when" question asking which part of the day or which day would suit better.
- Phrase every answer option with the COM-B model of behaviour. Each option names ONE likely
  barrier, in the first person, and is tagged com_b:
    capability  = energy, tiredness, remembering, physical ability
    opportunity = time, other commitments, travel, place, weather, other people
    motivation  = wanting to, priorities, mood
  Across a "why" question's options, cover all three components. Use 4-6 options and always end
  with "Something else" (id "other", com_b "other"). For a "when" question tag options
  "opportunity".
- Be non-judgmental: blame the time, never the student. No "you should". Keep the question
  under 200 characters and each option under 60.
- Use the calendar: if a busy period sits right before or after the time, an option about that
  is likely. Busy periods show only that the student is booked, not what they are doing.

Data (JSON):
{json.dumps(data, indent=2)}

Reply with JSON only, in this shape:
{QUESTIONS_SCHEMA}"""


def second_schedule_prompt(context: dict[str, Any]) -> str:
    """Prompt c): user feedback + infeasible schedules + calendar -> alternative schedules."""
    data = {key: context[key] for key in (
        "today", "timezone", "plan_window", "infeasible", "feedback", "rejected_times",
        "other_plan_items", "upcoming_calendar", "free_gaps", "preferences")}
    return f"""A university student said some activity times in their plan aren't feasible and
told you why. Propose exactly one alternative for each infeasible item.

Rules:
- Address the barrier the student named, using its COM-B component:
    opportunity -> move to a time and place their calendar and situation allow
    capability  -> a time they have more energy or that is easier to remember, or a smaller
                   version (shorter, simpler)
    motivation  -> a smaller or more enjoyable version, at a time they chose
  Follow any "when" answer (part of the day, or another day).
- Timed alternatives must sit fully inside one of free_gaps, inside plan_window, last at most 60
  minutes, not start at any of rejected_times, and not overlap other_plan_items.
- Unless a "when" answer says otherwise, follow the student's saved preferences for that
  activity (morning 8-11, midday 11-14, afternoon 14-17, evening 17-20; every day or one
  weekday): a "prefer" time first, a "prefer_not" time only if nothing else is free.
- "because": one sentence, at most 200 characters, that reflects the student's reason without
  blame and says how this change addresses it.
- No medical advice and no promises.

Data (JSON):
{json.dumps(data, indent=2)}

Reply with JSON only, in this shape:
{ALTERNATIVES_SCHEMA}"""


# ---------------------------------------------------------------- request bodies


class RoundInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journey: Journey = "reactive"
    session_id: str = Field(max_length=64)
    item_ids: list[str] = Field(min_length=1, max_length=6)


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: str = Field(max_length=64)
    option_id: str = Field(max_length=64)
    free_text: str | None = Field(default=None, max_length=280)


class AnswersInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[AnswerIn] = Field(min_length=1, max_length=12)


# ---------------------------------------------------------------- model + checks


def _model():
    return current_app.config.get("LLM")


def _ask(step: str, written_by: dict, prompt: str, schema: dict, key: str, usable) -> list | None:
    """The list under `key` from the model, or None when the rules should write this step."""
    model = _model()
    if model is None:
        written_by[step] = {"source": "rules", "fallback_reason": "model_off"}
        return None
    try:
        reply = model.complete(prompt, schema, system=SYSTEM)
        items = reply.get(key) if isinstance(reply, dict) else None
        if not isinstance(items, list):
            raise ModelError("wrong_shape")
        items = usable(items)
        if not items:
            raise ModelError("nothing_usable")
    except ModelError as error:
        written_by[step] = {"source": "rules", "fallback_reason": error.code}
        return None
    except Exception:  # a broken model must never break the plan review
        current_app.logger.exception("Model failed during %s.", step)
        written_by[step] = {"source": "rules", "fallback_reason": "unexpected_error"}
        return None
    written_by[step] = {"source": "model", "model": model.name}
    return items


def validate_questions(raw: list, infeasible: dict[str, dict]) -> list[dict]:
    """Keep well-formed, safe COM-B questions: at most 2 per item, each ending in "other"."""
    kept, seen, per_item = [], set(), {}
    for q in raw:
        if not isinstance(q, dict):
            continue
        options = q.get("options") or []
        try:
            ok = (
                re.match(ID, q["id"]) and q["id"] not in seen
                and q["item_id"] in infeasible and q["kind"] in {"why", "when"}
                and 0 < len(q["text"]) <= 200
                and 3 <= len(options) <= 7
                and all(re.match(ID, o["id"]) and 0 < len(o["label"]) <= 60
                        and o["com_b"] in {*COM_B, "other"} for o in options)
                and len({o["id"] for o in options}) == len(options)
                and options[-1]["id"] == "other"
                and not reactive.unsafe_text(q["text"], *[o["label"] for o in options])
            )
            if ok and q["kind"] == "why":
                ok = {o["com_b"] for o in options} >= set(COM_B)
        except (KeyError, TypeError):
            ok = False
        if not ok or per_item.get(q["item_id"], 0) >= MAX_QUESTIONS_PER_ITEM:
            continue
        seen.add(q["id"])
        per_item[q["item_id"]] = per_item.get(q["item_id"], 0) + 1
        kept.append({
            "id": q["id"], "item_id": q["item_id"], "kind": q["kind"], "text": q["text"],
            "options": [{"id": o["id"], "label": o["label"], "com_b": o["com_b"]}
                        for o in options],
            "allow_free_text": True,
        })
    # Every infeasible item needs a "why" question, or the rules write the whole step.
    if {q["item_id"] for q in kept if q["kind"] == "why"} != set(infeasible):
        return []
    return kept


def rule_questions(infeasible: dict[str, dict], tz: str) -> list[dict]:
    questions = []
    for item_id, item in infeasible.items():
        questions.append({
            "id": f"why_{item_id}"[:40], "item_id": item_id, "kind": "why",
            "text": f"What makes {_when(item, tz)} tricky for the {_lower_first(item['title'])}?",
            "options": WHY_OPTIONS, "allow_free_text": True,
        })
        questions.append({
            "id": f"when_{item_id}"[:40], "item_id": item_id, "kind": "when",
            "text": "Which time would suit you better?", "options": [
                *WHEN_OPTIONS[:-1], {**WHEN_OPTIONS[-1], "id": "other",
                                     "label": "Any free time", "com_b": "other"}],
            "allow_free_text": False,
        })
    return questions


def _when(item: dict, tz: str) -> str:
    if not item.get("start"):
        return f"{dt.date.fromisoformat(item['date']):%A}"
    start = dt.datetime.fromisoformat(item["start"]).astimezone(ZoneInfo(tz))
    return f"{start:%A} at {start.strftime('%I:%M %p').lstrip('0')}"


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


# ---------------------------------------------------------------- loading + context


TABLES = {"reactive": "reactive_sessions", "proactive": "proactive_sessions"}
UPDATE = {"reactive": reactive._update, "proactive": proactive._update}


def _session(user: str, journey: str, session_id: str) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            f"SELECT status, context, plan FROM {TABLES[journey]} WHERE id = ? AND user_id = ?",
            (session_id, user),
        ).fetchone()
    if not row:
        raise LoopError("not_found", "Start a new check-in.", 404)
    if row["status"] != "planned" or not row["plan"]:
        raise LoopError("wrong_step", "This plan has already started.", 409)
    return {"context": json.loads(row["context"]), "plan": json.loads(row["plan"])}


def _rounds(user: str, journey: str, session_id: str) -> list[dict]:
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT * FROM schedule_rounds WHERE user_id = ? AND journey = ? AND session_id = ? "
            "ORDER BY round",
            (user, journey, session_id),
        ).fetchall()
    return [{**dict(r), **{k: json.loads(r[k]) if r[k] else None
                          for k in ("infeasible", "questions", "answers", "alternatives",
                                    "written_by")}} for r in rows]


def _calendar_context(user: str, session: dict, clock: reactive.Clock) -> dict:
    """The next n days: the rest of the plan window, read fresh."""
    context, plan = session["context"], session["plan"]
    window = plan["window"]
    start = max(clock.today, dt.date.fromisoformat(window["start_date"]))
    end = dt.date.fromisoformat(window["end_date"])
    if start >= end:
        raise LoopError("plan_over", "This plan's days have passed.", 409)
    calendar = reactive.read_calendar(user, start, end, clock.timezone, clock.today,
                                      clock.mode, context.get("calendar_scenario", "busy"))
    upcoming = reactive.busy_by_day(calendar, start, end, clock.timezone)
    gaps = reactive.free_gaps(upcoming, clock.timezone, clock.now)
    return {"window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
            "upcoming": upcoming, "gaps": gaps,
            "prefs": feedback_prefs.list_preferences(user)}  # per activity, used by the rules


def _public(item: dict) -> dict:
    return {k: item.get(k) for k in ("id", "date", "start", "end", "title")}


# ---------------------------------------------------------------- a) + b) questions


def start_round(user: str, body: RoundInput, clock: reactive.Clock) -> dict:
    session = _session(user, body.journey, body.session_id)
    items = {i["id"]: i for i in session["plan"]["items"]}
    if not set(body.item_ids) <= items.keys():
        raise LoopError("not_found", "That plan item no longer exists.", 404)
    previous = _rounds(user, body.journey, body.session_id)
    if previous and previous[-1]["alternatives"] is None:
        raise LoopError("wrong_step", "Answer the open questions first.", 409)
    round_no = len(previous) + 1
    infeasible = {i: items[i] for i in body.item_ids}
    # Stop looping for items that have had MAX_ROUNDS new times: the student picks the time.
    # Any other infeasible items stay marked and are asked about on the next Continue.
    spent = [item for item in infeasible.values()
             if _times_asked(item["id"], previous) >= MAX_ROUNDS]
    if spent:
        flexible = [_at_own_time(item) for item in spent]
        _replace_items(user, body.journey, body.session_id, session["plan"], flexible)
        return {"status": "round_limit", "round": round_no, "items": flexible}

    calendar = _calendar_context(user, session, clock)
    rejected = sorted({i["start"] for r in previous for i in r["infeasible"] if i.get("start")}
                      | {i["start"] for i in infeasible.values() if i.get("start")})
    prompt_context = {
        "today": clock.today.isoformat(), "timezone": clock.timezone,
        "plan_window": calendar["window"],
        "infeasible": [_public(i) for i in infeasible.values()],
        "rejected_times": rejected, "upcoming_calendar": calendar["upcoming"],
        "preferences": feedback_prefs.for_prompt(calendar["prefs"]),
    }
    written_by: dict = {}
    questions = _ask("questions", written_by, first_schedule_prompt(prompt_context),
                     QUESTIONS_FORMAT, "questions",
                     lambda raw: validate_questions(raw, infeasible))
    if questions is None:
        questions = rule_questions(infeasible, clock.timezone)

    round_id = secrets.token_urlsafe(12)
    with transaction(database(), write=True) as db:
        db.execute(
            "INSERT INTO schedule_rounds (id, user_id, journey, session_id, round, infeasible, "
            "questions, written_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (round_id, user, body.journey, body.session_id, round_no,
             json.dumps(list(infeasible.values())),
             json.dumps(questions), json.dumps(written_by), clock.now.isoformat()),
        )
    return {"status": "questions", "round_id": round_id, "round": round_no,
            "questions": questions, "source": written_by["questions"]["source"]}


# ---------------------------------------------------------------- c) + d) alternatives


def finish_round(user: str, round_id: str, body: AnswersInput, clock: reactive.Clock) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            "SELECT journey, session_id FROM schedule_rounds WHERE id = ? AND user_id = ?",
            (round_id, user)).fetchone()
    if not row:
        raise LoopError("not_found", "That round no longer exists.", 404)
    journey = row["journey"]
    rnd = next(r for r in _rounds(user, journey, row["session_id"]) if r["id"] == round_id)
    if rnd["alternatives"] is not None:
        raise LoopError("wrong_step", "These answers were already sent.", 409)
    session = _session(user, journey, rnd["session_id"])

    questions = {q["id"]: q for q in rnd["questions"]}
    answers = {a.question_id: a for a in body.answers}
    if set(answers) != set(questions):
        raise LoopError("invalid_input", "Answer each question.", 400)
    for qid, a in answers.items():
        if a.option_id not in {o["id"] for o in questions[qid]["options"]}:
            raise LoopError("invalid_input", "Pick one of the options.", 400)
    message = reactive.safety_message([reactive.AnswerIn(
        question_id=a.question_id, option_id=a.option_id, free_text=a.free_text)
        for a in answers.values()])
    if message:
        return {"status": "safety", "message": message}

    infeasible = {i["id"]: i for i in rnd["infeasible"]}
    user_feedback = []
    for qid, a in answers.items():
        q = questions[qid]
        option = next(o for o in q["options"] if o["id"] == a.option_id)
        user_feedback.append({
            "item_id": q["item_id"], "kind": q["kind"], "question": q["text"],
            "answer": option["label"], "option_id": option["id"], "com_b": option["com_b"],
            "free_text": (a.free_text or "").strip() or None,
        })

    calendar = _calendar_context(user, session, clock)
    others = [i for i in session["plan"]["items"] if i["id"] not in infeasible]
    rejected = sorted({i["start"] for r in _rounds(user, journey, rnd["session_id"])
                       for i in r["infeasible"] if i.get("start")})
    prompt_context = {
        "today": clock.today.isoformat(), "timezone": clock.timezone,
        "plan_window": calendar["window"], "infeasible": [_public(i) for i in infeasible.values()],
        "feedback": user_feedback, "rejected_times": rejected,
        "other_plan_items": [_public(i) for i in others],
        "upcoming_calendar": calendar["upcoming"], "free_gaps": calendar["gaps"],
        "preferences": feedback_prefs.for_prompt(calendar["prefs"]),
    }
    written_by = rnd["written_by"]
    checks = dict(infeasible=infeasible, others=others, rejected=set(rejected), calendar=calendar,
                  tz=clock.timezone, round_no=rnd["round"])
    from_model = _ask("alternatives", written_by, second_schedule_prompt(prompt_context),
                      ALTERNATIVES_FORMAT, "alternatives",
                      lambda raw: validate_alternatives(raw, **checks)) or []
    by_item = {a["replaces"]: a for a in from_model}
    taken = list(others) + list(by_item.values())
    for item_id, item in infeasible.items():  # rules fill any item the model didn't
        if item_id not in by_item:
            mine = [f for f in user_feedback if f["item_id"] == item_id]
            by_item[item_id] = rule_alternative(item, mine, taken=taken, **{
                k: v for k, v in checks.items() if k not in {"infeasible", "others"}})
            taken.append(by_item[item_id])
    alternatives = [by_item[i] for i in infeasible]

    _replace_items(user, journey, rnd["session_id"], session["plan"], alternatives)
    with transaction(database(), write=True) as db:
        db.execute("UPDATE schedule_rounds SET answers = ?, alternatives = ?, written_by = ? "
                   "WHERE id = ?", (json.dumps(user_feedback), json.dumps(alternatives),
                                    json.dumps(written_by), round_id))
    return {
        "status": "alternatives", "round": rnd["round"], "alternatives": alternatives,
        "source": "model" if from_model and len(from_model) == len(infeasible) else "rules",
        # Offered as "Remember for future plans?"; nothing is saved until the student says so.
        # Asked about once the plan is confirmed ("Does that come up a lot?").
        "timing_reasons": timing_reasons(user, infeasible, user_feedback, clock.timezone),
    }


# "Why" answers about the time itself, and how each is said back while planning.
TIMING_REASONS = {
    "booked": "something else is booked then",
    "travel": "you'll be commuting or travelling then",
    "tired": "you'll be too tired then",
    "mood": "you won't feel like it then",
}
OFTEN = re.compile(r"\b(always|usually|every ?day|daily|most days|every (?:morning|evening|"
                   r"afternoon|night)|all the time)\b")


def timing_reasons(user: str, infeasible: dict, feedback: list[dict], tz: str) -> list[dict]:
    """Reasons about timing, for "Does that come up a lot?" once the plan is confirmed.

    One row per item whose "why" answer was about the time (booked, travelling, too tired,
    not feeling it), or whose typed reason names a part of the day. Nothing is saved here:
    the student answers Just this time / Most <weekday>s / Most days.
    """
    zone = ZoneInfo(tz)
    rows = []
    for f in feedback:
        item = infeasible.get(f["item_id"], {})
        if f["kind"] != "why" or not item.get("start"):
            continue
        start = dt.datetime.fromisoformat(item["start"]).astimezone(zone)
        window = feedback_prefs.window_of(start)
        typed = f["free_text"] or ""
        reason = f["option_id"] if f["option_id"] in TIMING_REASONS else classify(typed) if typed else None
        said = [p["window"] for p in feedback_prefs.detect(typed) if p["stance"] == "avoid"] if typed else []
        if said:
            window = said[0]  # "not in the afternoon" is about the afternoon
        elif reason not in TIMING_REASONS:
            continue
        if not window:
            continue
        weekday = feedback_prefs.WEEKDAYS[start.weekday()]
        named = feedback_prefs.weekday_in(typed) if typed else None
        preselect = "weekday" if named == weekday else "daily" if typed and OFTEN.search(
            typed.lower()) else "one_off"
        activity, activity_label = feedback_prefs.activity_of(item["title"])
        rows.append({
            "item_id": item["id"], "title": item["title"],
            "activity": activity, "activity_label": activity_label,
            "window": window, "weekday": weekday,
            "when": f"{weekday.capitalize()} {window}",
            # Their own words when they typed them, otherwise the reason they picked.
            "because": f"you said \u201c{typed[:80]}\u201d" if typed else TIMING_REASONS[reason],
            "preselect": preselect,
            "conflicts": {
                "weekday": feedback_prefs.conflict(user, item["title"], window, weekday, "prefer_not"),
                "daily": feedback_prefs.conflict(user, item["title"], window, "every", "prefer_not"),
            },
        })
    return rows


def validate_alternatives(raw: list, *, infeasible: dict, others: list, rejected: set,
                          calendar: dict, tz: str, round_no: int) -> list[dict]:
    """Keep alternatives that pass the plan checks and the feedback-loop rules."""
    kept, taken = [], list(others)
    for alt in raw:
        if not isinstance(alt, dict) or alt.get("replaces") not in infeasible:
            continue
        if any(k["replaces"] == alt["replaces"] for k in kept):
            continue
        if alt.get("com_b") not in COM_B or not isinstance(alt.get("because"), str):
            continue
        item = _as_item(infeasible[alt["replaces"]], alt, round_no)
        if item is None or not _fits(item, rejected=rejected, calendar=calendar, taken=taken,
                                     tz=tz):
            continue
        taken.append(item)
        kept.append(item)
    return kept


def _as_item(original: dict, alt: dict, round_no: int) -> dict | None:
    candidate = {
        "id": _next_id(original["id"], round_no), "date": alt.get("date"),
        "start": alt.get("start"), "end": alt.get("end"), "repeat": "once",
        "title": alt.get("title") or original["title"], "rationale": alt.get("because", ""),
        "evidence_refs": [], "revised": True,
    }
    try:
        item = reactive.PlanItem.model_validate(candidate).model_dump(mode="json")
    except ValidationError:
        return None
    if reactive.unsafe_text(item["title"], item["rationale"]):
        return None
    return {**item, "replaces": original["id"], "com_b": alt.get("com_b"),
            "needs_calendar_check": False}


def _base_id(item_id: str) -> str:
    return re.sub(r"_r\d+$", "", item_id)[:34]


def _next_id(item_id: str, round_no: int) -> str:
    return f"{_base_id(item_id)}_r{round_no}"


def _times_asked(item_id: str, rounds: list[dict]) -> int:
    """How many earlier rounds included this item, under any of its ids."""
    base = _base_id(item_id)
    return sum(any(_base_id(i["id"]) == base for i in r["infeasible"]) for r in rounds)


def _at_own_time(item: dict) -> dict:
    """The item with no fixed time. It replaces itself, so `replaces` is its own current id."""
    suffix = " at a time you choose"
    title = item["title"]
    if not title.endswith(suffix):
        title = title[:90 - len(suffix)] + suffix
    return {**item, "start": None, "end": None, "revised": True, "title": title,
            "rationale": "We couldn't find a time that works, so pick one that suits you.",
            "replaces": item["id"], "com_b": None, "needs_calendar_check": False}


def _fits(item: dict, *, rejected: set, calendar: dict, taken: list, tz: str) -> bool:
    window = calendar["window"]
    if not window["start_date"] <= item["date"] < window["end_date"]:
        return False
    if item["start"] is None:
        return True
    start = dt.datetime.fromisoformat(item["start"])
    end = dt.datetime.fromisoformat(item["end"])
    if item["start"] in rejected:
        return False
    if not any(dt.datetime.fromisoformat(g["start"]) <= start
               and end <= dt.datetime.fromisoformat(g["end"]) for g in calendar["gaps"]):
        return False  # outside free time
    for other in taken:
        if other.get("start") and start < dt.datetime.fromisoformat(other["end"]) and \
                dt.datetime.fromisoformat(other["start"]) < end:
            return False
    return True


def rule_alternative(item: dict, answers: list[dict], *, taken: list, rejected: set,
                     calendar: dict, tz: str, round_no: int) -> dict:
    """One new time for an item, from the COM-B reason and the "when" answer."""
    zone = ZoneInfo(tz)
    why = next((a for a in answers if a["kind"] == "why"), None)
    when = next((a["option_id"] for a in answers if a["kind"] == "when"), None)
    reason = why["option_id"] if why and why["option_id"] in BECAUSE else "other"
    com_b = why["com_b"] if why and why["com_b"] in COM_B else "opportunity"
    typed = (why or {}).get("free_text") or ""
    if reason == "other" and typed:  # read the student's own words
        if any(p["stance"] == "avoid" for p in feedback_prefs.detect(typed)):
            com_b = "opportunity"  # "not in the afternoon" is about timing, not motivation
        elif classify(typed):
            reason = classify(typed)
            com_b = REASON_COM_B[reason]
    original = dt.datetime.fromisoformat(item["start"]).astimezone(zone) if item.get(
        "start") else None
    minutes = _minutes(item)
    title = item["title"]
    if reason in {"tired", "mood"}:
        minutes = max(5, int(round(minutes / 2 / 5) * 5))
        title = _with_minutes(title, minutes)
    if reason == "place":
        title = f"Indoor {_lower_first(title)}"

    windows = set(TIME_WINDOWS)
    if typed:  # "not in the afternoon, mornings are better" shapes this time too
        said = feedback_prefs.detect(typed)
        windows = windows - {p["window"] for p in said if p["stance"] == "avoid"} or windows
        liked = {p["window"] for p in said if p["stance"] == "prefer"}
        if liked and when not in TIME_WINDOWS:
            windows = liked
    if when in TIME_WINDOWS:
        windows = {when}
    prefer = original.time() if original and (reason == "forget" or when is None) else None
    days = [dt.date.fromisoformat(calendar["window"]["start_date"]) + dt.timedelta(days=n)
            for n in range((dt.date.fromisoformat(calendar["window"]["end_date"])
                            - dt.date.fromisoformat(calendar["window"]["start_date"])).days)]
    if when == "another_day" and original:
        days = [d for d in days if d != original.date()]

    def allowed(start: dt.datetime) -> bool:
        if original and reason in {"booked", "travel"} and \
                abs((start - original).total_seconds()) < 3600:
            return False
        if original and reason == "tired" and when is None and \
                _window_of(start) == _window_of(original):
            return False
        candidate = {"date": start.date().isoformat(), "start": start.isoformat(),
                     "end": (start + dt.timedelta(minutes=minutes)).isoformat()}
        return _fits(candidate, rejected=rejected, calendar=calendar, taken=taken, tz=tz)

    start, note = None, None
    if when in TIME_WINDOWS:  # the student just named this time: it wins
        start = _first_slot(days, windows, minutes, prefer, zone, allowed)
    else:  # saved preferences for this activity: preferred, then neutral, then prefer-not
        activity, _ = feedback_prefs.activity_of(title)
        for tier in range(3):
            for day in days:
                allowed_here = {w for w in windows if feedback_prefs.rank(
                    calendar.get("prefs", []), activity, day, w)[0] == tier}
                start = _first_slot([day], allowed_here, minutes, prefer, zone,
                                    allowed) if allowed_here else None
                if start:
                    break
            if start:
                break
        if start:
            score, decided = feedback_prefs.rank(calendar.get("prefs", []), activity,
                                                 start.date(), _window_of(start) or "")
            if score == 2 and decided:
                note = (f"Couldn\u2019t keep \u201c{feedback_prefs.lower_first(decided['label'])}"
                        "\u201d: no other free time.")
    because = BECAUSE[reason]
    if start is None:
        return {**item, "id": _next_id(item["id"], round_no), "start": None, "end": None,
                "title": (title[:70] + " at a time you choose"), "revised": True,
                "rationale": "No free time fits that, so pick a time that works for you.",
                "replaces": item["id"], "com_b": com_b, "needs_calendar_check": False}
    return {**item, "id": _next_id(item["id"], round_no), "date": start.date().isoformat(),
            "start": start.isoformat(),
            "end": (start + dt.timedelta(minutes=minutes)).isoformat(), "title": title[:90],
            "rationale": because, "revised": True, "repeat": "once", "replaces": item["id"],
            "com_b": com_b, "needs_calendar_check": False,
            **({"preference_note": note} if note else {})}


def _first_slot(days, windows, minutes, prefer, zone, allowed):
    for day in days:
        options = []
        for name in windows:
            lo, hi = TIME_WINDOWS[name]
            cursor = dt.datetime.combine(day, dt.time(lo), zone)
            while cursor + dt.timedelta(minutes=minutes) <= dt.datetime.combine(
                    day, dt.time(hi), zone):
                if allowed(cursor):
                    options.append(cursor)
                cursor += dt.timedelta(minutes=15)
        if options:
            if prefer is None:
                return min(options)
            target = dt.datetime.combine(day, prefer, zone)
            return min(options, key=lambda c: (abs((c - target).total_seconds()), c))
    return None


def _window_of(moment: dt.datetime) -> str | None:
    return next((n for n, (lo, hi) in TIME_WINDOWS.items() if lo <= moment.hour < hi), None)


def _minutes(item: dict) -> int:
    if item.get("start") and item.get("end"):
        span = dt.datetime.fromisoformat(item["end"]) - dt.datetime.fromisoformat(item["start"])
        return max(5, round(span.total_seconds() / 60))
    found = re.search(r"(\d+)[- ]?min", item["title"])
    return int(found.group(1)) if found else 15


def _with_minutes(title: str, minutes: int) -> str:
    if re.search(r"\d+[- ]?minute", title):
        return re.sub(r"\d+([- ]?)minute", rf"{minutes}\g<1>minute", title, count=1)
    return f"{title} ({minutes} min)"


def _replace_items(user: str, journey: str, session_id: str, plan: dict, new: list[dict]) -> None:
    replaced = {n.get("replaces", n["id"]): n for n in new}
    plan["items"] = [replaced.get(i["id"], i) for i in plan["items"]]
    # A model call can take seconds: never rewrite a plan that was started (and booked) meanwhile.
    try:
        UPDATE[journey](user, session_id, expect="planned", plan=plan)
    except reactive.ReactiveError as error:
        raise LoopError(error.code, error.message, error.status) from error
