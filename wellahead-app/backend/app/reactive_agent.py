"""The model side of the reactive journey.

`RuleBasedAgent` is a deterministic stand-in so the app, tests and demo run without a model.
To use an LLM, write a class with the same three methods (see `LLMAgent` below), send
`first_prompt(context)` / `second_prompt(context)` to the model, parse its JSON and return it.
Set `app.config["REACTIVE_AGENT"]` to an instance. reactive.py validates whatever comes back,
so a malformed answer is dropped rather than shown to the student.
"""

import datetime as dt
import json
from collections.abc import Callable
from typing import Any

# ---------------------------------------------------------------- prompts

QUESTION_SCHEMA = """{
  "questions": [
    {
      "id": "q_steps",                       // lowercase, letters/digits/underscores
      "text": "...",                         // at most 320 characters
      "options": [{"id": "desk", "label": "Mostly sitting or studying"}, ...,
                  {"id": "other", "label": "Something else"}],
      "allow_free_text": true,
      "evidence_refs": ["cmp_steps", "cal_past"],
      "why": "..."                           // one sentence: why this answer changes the plan
    }
  ]
}"""

PLAN_SCHEMA = """{
  "items": [
    {
      "id": "walk_1",
      "date": "YYYY-MM-DD",                  // inside plan_window
      "start": "YYYY-MM-DDTHH:MM:SS±HH:MM",  // optional; must sit inside one of free_gaps
      "end":   "YYYY-MM-DDTHH:MM:SS±HH:MM",  // optional; at most 60 minutes after start
      "repeat": "once" | "daily",
      "title": "...",                        // at most 90 characters
      "rationale": "...",                    // at most 200 characters, cite the evidence
      "evidence_refs": ["cmp_steps", "ans_q_steps"]
    }
  ]
}"""


def first_prompt(context: dict[str, Any]) -> str:
    """Prompt 1: recent changes + past busy periods -> follow-up questions."""
    data = {
        key: context[key]
        for key in ("today", "timezone", "n_days", "window", "comparisons", "flagged",
                    "past_calendar", "busiest_days", "evening_busy_days")
    }
    return f"""You are WellAhead, a wellness assistant for university students.
A student's recent wearable data changed compared with their usual pattern. Before suggesting
anything, ask at most 2 short follow-up questions that would change what you recommend.

How to write each question:
- Open with one neutral observation from the data (a number, or a busy day by weekday name).
- Then ask one open, non-judgmental question about what got in the way. No "you should".
- Offer 3-5 answer options covering the likely causes, including "Felt unwell" (id "unwell")
  and "Something else" (id "other").
- Consider that missing days may mean the watch wasn't worn, and that busy calendar time
  shows only that the student was booked, not what they were doing.
- Ask only about flagged metrics. Never diagnose or mention stress levels.

Data (JSON; "daily" values of null mean no record, not zero):
{json.dumps(data, indent=2)}

Reply with JSON only, in this shape:
{QUESTION_SCHEMA}"""


def second_prompt(context: dict[str, Any]) -> str:
    """Prompt 2: answers + upcoming busy periods -> recovery plan."""
    data = {
        key: context[key]
        for key in ("today", "timezone", "comparisons", "flagged", "answers", "plan_window",
                    "upcoming_calendar", "free_gaps")
    }
    return f"""You are WellAhead, a wellness assistant for university students.
Make a small 3-day recovery plan that moves the flagged metrics back toward the student's usual.

Rules:
- 2 to 4 items. Each is a small, specific action that takes at most 30 minutes.
- Use the student's answers: address the reason they gave, not a generic fix.
- Timed items must sit fully inside one of free_gaps. Gaps are candidates, not confirmed free
  time, so keep timed items short. Items without a fixed time (e.g. a bedtime routine) omit
  start and end.
- Don't repeat an approach the student said didn't work. No medical advice, no targets that
  promise to restore a metric.

Data (JSON):
{json.dumps(data, indent=2)}

Reply with JSON only, in this shape:
{PLAN_SCHEMA}"""


class LLMAgent:
    """Template for the real agent. `complete` sends a prompt and returns the model's text."""

    def __init__(self, complete: Callable[[str], str]):
        self.complete = complete

    def follow_up_questions(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        return json.loads(self.complete(first_prompt(context))).get("questions", [])

    def recovery_plan(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        return json.loads(self.complete(second_prompt(context))).get("items", [])

    def revise_item(self, context, item, reason_id):
        # Simplest correct option until there's a revise prompt: reuse the rule-based search.
        return RuleBasedAgent().revise_item(context, item, reason_id)


# ---------------------------------------------------------------- rule-based stand-in


def _weekday(day: str) -> str:
    return dt.date.fromisoformat(day).strftime("%A")


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _duration(minutes: float) -> str:
    minutes = round(abs(minutes))
    hours, rest = divmod(minutes, 60)
    return f"{hours}h {rest:02d}m" if hours else f"{rest} min"


def slot(gap: dict[str, str], minutes: int = 15) -> tuple[dt.datetime, dt.datetime] | None:
    """Where to put a short activity in a gap: right after a busy block, else around lunch."""
    start, end = dt.datetime.fromisoformat(gap["start"]), dt.datetime.fromisoformat(gap["end"])
    length = dt.timedelta(minutes=minutes)
    if end - start < length:
        return None
    if start.hour > 8 or start.minute:  # the gap follows a busy block (or starts later today)
        return start, start + length
    lunch = start.replace(hour=12, minute=30)
    begin = min(max(start, lunch), end - length)
    return begin, begin + length


OTHER = {"id": "other", "label": "Something else"}
UNWELL = {"id": "unwell", "label": "Felt unwell"}


class RuleBasedAgent:
    def follow_up_questions(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        by_metric = {c["metric"]: c for c in context["comparisons"] if c["flagged"]}
        questions = []

        steps = by_metric.get("steps")
        if steps:
            recent, usual = steps["recent"], round(steps["usual"])
            if steps["direction"] == "lower":
                text = f"Your steps averaged {recent:,} a day, below your usual {usual:,}."
                busiest = [_weekday(d["date"]) for d in context["busiest_days"][:2]]
                if busiest:
                    verb = "was your busiest day" if len(busiest) == 1 else "were your busiest days"
                    text += f" {_join(busiest)} {verb}."
                missing = steps["total_days"] - steps["usable_days"]
                if missing:
                    text += f" {missing} {'day has' if missing == 1 else 'days have'} no record."
                text += " What got in the way of moving around?"
                options = [
                    {"id": "desk", "label": "Mostly sitting or studying"},
                    {"id": "watch_off", "label": "Watch was off or charging"},
                    UNWELL,
                    OTHER,
                ]
            else:
                text = f"Your steps averaged {recent:,} a day, above your usual {usual:,}. What changed?"
                options = [
                    {"id": "walking", "label": "Walking more to get places"},
                    {"id": "exercise", "label": "Added exercise"},
                    OTHER,
                ]
            questions.append({
                "id": "q_steps", "text": text, "options": options, "allow_free_text": True,
                "evidence_refs": ["cmp_steps", "cal_past"],
                "why": "Fewer recorded steps can mean less walking or a watch that wasn’t worn, "
                       "and each needs a different plan.",
            })

        sleep = by_metric.get("sleep")
        if sleep:
            recent, usual = sleep["recent"], sleep["usual"]
            if sleep["direction"] == "lower":
                text = (f"You slept about {_duration(recent)} a night, {_duration(usual - recent)} "
                        f"less than your usual {_duration(usual)}.")
                evenings = [_weekday(d) for d in context["evening_busy_days"][:2]]
                if evenings:
                    text += f" Your calendar ran late on {_join(evenings)}."
                text += " What was cutting into your sleep?"
                options = [
                    {"id": "late_work", "label": "Late-night work or study"},
                    {"id": "wind_down", "label": "Couldn’t wind down"},
                    {"id": "social", "label": "Late plans with friends"},
                    UNWELL,
                    OTHER,
                ]
            else:
                text = (f"You slept about {_duration(recent)} a night, more than your usual "
                        f"{_duration(usual)}. Anything behind that?")
                options = [{"id": "catch_up", "label": "Catching up on rest"}, UNWELL, OTHER]
            questions.append({
                "id": "q_sleep", "text": text, "options": options, "allow_free_text": True,
                "evidence_refs": ["cmp_sleep", "cal_past"],
                "why": "Your calendar shows when you were booked, not why you were up late.",
            })
        return questions

    def recovery_plan(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        answers = {a["question_id"]: a["option_id"] for a in context.get("answers", [])}
        by_metric = {c["metric"]: c for c in context["comparisons"] if c["flagged"]}
        first_day = context["plan_window"]["start_date"]
        items: list[dict[str, Any]] = []

        steps = by_metric.get("steps")
        steps_lower = bool(steps) and steps["direction"] == "lower"
        if steps_lower and answers.get("q_steps") == "watch_off":
            # The drop may be missing data, so defer activity suggestions until records are fuller.
            items.append({
                "id": "watch", "date": first_day, "repeat": "daily",
                "title": "Keep your watch on from morning to evening",
                "rationale": "Your watch was off for part of this period, so the drop may be "
                             "missing data rather than less movement. Check again after a few "
                             "full days.",
                "evidence_refs": ["cmp_steps", "ans_q_steps"],
            })
        elif steps_lower:
            goal = f" Your goal is {steps['goal']:,} steps." if steps["goal"] else ""
            title = ("15-minute walk between study blocks"
                     if answers.get("q_steps") == "desk" else "15-minute walk")
            # One walk per day, in the slot closest to midday.
            by_day: dict[dt.date, tuple[dt.datetime, dt.datetime]] = {}
            for gap in context["free_gaps"]:
                placed = slot(gap)
                if not placed:
                    continue
                day = placed[0].date()
                midday = placed[0].replace(hour=12, minute=30)
                if day not in by_day or abs(placed[0] - midday) < abs(by_day[day][0] - midday):
                    by_day[day] = placed
            used: set[str] = set()
            for start, end in sorted(by_day.values()):
                used.add(start.date().isoformat())
                items.append({
                    "id": f"walk_{len(used)}", "date": start.date().isoformat(),
                    "start": start.isoformat(), "end": end.isoformat(),
                    "title": title,
                    "rationale": "Fits an open stretch in your calendar." + goal,
                    "evidence_refs": ["cmp_steps", "cal_upcoming"],
                })
                if len(used) == 2:
                    break
            if not used:
                items.append({
                    "id": "walk_1", "date": first_day, "repeat": "daily",
                    "title": "Walk one trip you’d usually ride",
                    "rationale": "Adds steps without needing a free slot." + goal,
                    "evidence_refs": ["cmp_steps"],
                })

        sleep = by_metric.get("sleep")
        if sleep and sleep["direction"] == "lower":
            choice = answers.get("q_sleep")
            title, repeat = {
                "late_work": ("Stop late-night work 30 minutes earlier", "daily"),
                "wind_down": ("20-minute screens-off wind-down before bed", "daily"),
                "social": ("Pick one night to head home earlier", "once"),
            }.get(choice, ("Go to bed 20 minutes earlier", "daily"))
            items.append({
                "id": "sleep", "date": first_day, "repeat": repeat, "title": title,
                "rationale": "A small step back toward your usual sleep, not all the way at once.",
                "evidence_refs": ["cmp_sleep"] + (["ans_q_sleep"] if choice else []),
            })

        if not items:
            items.append({
                "id": "keep", "date": first_day, "repeat": "daily",
                "title": "Keep what’s working this week",
                "rationale": "Your change was upward, so there’s nothing to fix right now.",
                "evidence_refs": [f"cmp_{m}" for m in by_metric],
            })
        return items

    def revise_item(self, context: dict[str, Any], item: dict[str, Any], reason_id: str):
        if not item.get("start"):
            return {**item, "repeat": "once",
                    "title": ("Try once first: " + item["title"][0].lower() + item["title"][1:])[:90],
                    "rationale": "Scaled down after your feedback."}

        rejected = dt.datetime.fromisoformat(item["start"])
        taken = {i["start"] for i in context.get("plan_items", []) if i.get("start")}
        minute_of_day = rejected.hour * 60 + rejected.minute
        candidates = []
        for gap in context["free_gaps"]:
            placed = slot(gap)
            if not placed or placed[0] == rejected:
                continue
            start, end = placed
            if any(start.date().isoformat() == t[:10] for t in taken):
                continue
            if reason_id == "commute" and abs(start.hour * 60 + start.minute - minute_of_day) < 60:
                continue
            if reason_id == "other_plans" and start.date() == rejected.date():
                continue
            candidates.append((start, end))
        if reason_id == "too_tired":
            candidates.sort(key=lambda c: (c[0].hour, c[0].minute))
        if not candidates:
            return {**item, "start": None, "end": None, "repeat": "once",
                    "title": item["title"] + " at a time you choose",
                    "rationale": "No other open slot fits, so pick a time that works for you."}
        start, end = candidates[0]
        return {**item, "date": start.date().isoformat(), "start": start.isoformat(),
                "end": end.isoformat(), "rationale": "Moved after your feedback."}
