"""The model side of the proactive journey.

`RuleBasedProactiveAgent` is the deterministic agent. It is the default, and what tests and the
demo use. `LLMProactiveAgent` sends `first_prompt(context)` / `second_prompt(context)` to the
shared model (llm.py) and hands the step to the rules whenever the reply can't be used. The app
builds one when WELLAHEAD_ASSISTANT=model, and `app.config["PROACTIVE_AGENT"]` overrides either.
proactive.py validates whatever comes back, so a malformed answer is dropped rather than shown.

The system prompt and the plan-item schema are the reactive journey's, so both journeys hold a
model to the same rules and produce items the same validator accepts.
"""

import datetime as dt
import json
import logging
from collections.abc import Callable
from typing import Any

from .llm import Model, ModelError
from .proactive import SKIP_OPTIONS, validate_anticipations
from .reactive import validate_plan
from .reactive_agent import PLAN_FORMAT, PLAN_SCHEMA, SYSTEM, RuleBasedAgent, slot

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- prompts

ANTICIPATION_SCHEMA = """{
  "anticipations": [
    {
      "id": "ant_steps",                     // lowercase, letters/digits/underscores
      "metric": "steps" | "sleep",           // one entry per metric at most
      "dates": ["YYYY-MM-DD"],               // the days at issue, inside the window
      "reasoning": "...",                    // at most 240 characters, cite the calendar figures
      "evidence_refs": ["base_steps", "load_2026-12-11"]
    }
  ]
}"""


def _data(context: dict[str, Any], *keys: str) -> str:
    data = {key: context[key] for key in keys}
    data["preferences"] = context.get("preferences", [])  # saved timing preferences
    return json.dumps(data, indent=2)


def first_prompt(context: dict[str, Any]) -> str:
    """Prompt 1: the week ahead + the student's baselines -> what could slip, and why."""
    data = _data(
        context, "today", "timezone", "n_days", "window", "baselines", "usable_metrics",
        "day_load", "signals",
    )
    return f"""You are WellAhead, a wellness assistant for university students.
Read the student's calendar load for the days ahead and say which of their baselines could slip,
and why you think so. You are not predicting the future: you are pointing at specific commitments
that leave less room than usual for walking or for sleep.

How to write each entry:
- Cover at most one baseline per entry, and only baselines listed in usable_metrics.
- Name the days at issue in "dates", and ground "reasoning" in a figure from day_load or signals
  (busy minutes, open minutes, the time something starts or ends) and the weekday name.
- Say what about those commitments leaves less room, not what the student should do about it.
- Write nothing for a baseline the days ahead give no reason to raise. An empty list is a fine
  answer when the week looks ordinary.
- Busy calendar time shows only that the student is booked, not what they are doing, and open
  time is not confirmed free time. Never diagnose, and never mention stress levels.

Data (JSON; open_minutes counts unbooked time between 8 AM and 8 PM only):
{data}

Reply with JSON only, in this shape:
{ANTICIPATION_SCHEMA}"""


def second_prompt(context: dict[str, Any]) -> str:
    """Prompt 2: anticipations + the student's view of them -> a small mitigation plan."""
    data = _data(
        context, "today", "timezone", "baselines", "anticipations", "feedback", "planning_for",
        "window", "upcoming_calendar", "free_gaps", "day_load",
    )
    return f"""You are WellAhead, a wellness assistant for university students.
Suggest a small plan that protects the student's routine over the days ahead, for the
anticipations listed in planning_for.

Rules:
- 2 to 4 items. Each is a small, specific action that takes at most 30 minutes.
- Only address anticipations listed in planning_for. The student has said the others are wrong or
  already handled, so leave those alone.
- Use what the student said in feedback: answer the reason they gave, not a generic fix.
- Put each item on or before the day it protects, so it is in place in time.
- Timed items must sit fully inside one of free_gaps. Gaps are candidates, not confirmed free
  time, so keep timed items short. Give at least one suitable activity a time when a gap fits.
  Set repeat to "once" for timed items. For flexible activities, set start and end to null.
- No medical advice, and no targets that promise to hold a metric steady.
- Follow the student's saved timing preferences. Each is for one activity, a part of the day
  (morning 8-11, midday 11-14, afternoon 14-17, evening 17-20) and every day or one weekday.
  For that activity, use a "prefer" time when one is free, and a "prefer_not" time only if
  nothing else is free. A weekday preference beats an every-day one.

Data (JSON):
{data}

Reply with JSON only, in this shape:
{PLAN_SCHEMA}"""


def _object(**properties: Any) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


_TEXT = {"type": "string"}
# The JSON shape the model must reply in. Lengths, ids, metrics and dates are checked in
# proactive.py, so this only has to get the model into the right structure.
ANTICIPATIONS_FORMAT = _object(anticipations={"type": "array", "items": _object(
    id=_TEXT, metric={"type": "string", "enum": ["steps", "sleep"]},
    dates={"type": "array", "items": {"type": "string", "format": "date"}},
    reasoning=_TEXT, evidence_refs={"type": "array", "items": _TEXT},
)})


class LLMProactiveAgent:
    """Asks the model for each step and hands the step to `fallback` when the reply can't be used.

    That covers a model that is unreachable, declines, replies in the wrong shape, or writes
    nothing that passes proactive.py's checks. The student gets a look ahead either way, and
    `context["written_by"]` records which of the two wrote each step.

    `_ask` mirrors reactive_agent.LLMAgent._ask. The two should become one helper when the shared
    journey module lands; until then they are kept deliberately identical.
    """

    def __init__(self, model: Model, fallback: "RuleBasedProactiveAgent | None" = None):
        self.model = model
        self.fallback = fallback or RuleBasedProactiveAgent()

    def _ask(self, step: str, key: str, context: dict[str, Any], prompt: str,
             schema: dict[str, Any], usable: Callable[[list], Any]) -> list | None:
        """The list under `key` in the model's reply, or None when the fallback should write it."""
        try:
            reply = self.model.complete(prompt, schema, system=SYSTEM)
            items = reply.get(key) if isinstance(reply, dict) else None
            if not isinstance(items, list):
                raise ModelError("wrong_shape")
            if not usable(items):
                raise ModelError("nothing_usable")
        except ModelError as error:
            reason = error.code
        except Exception:  # a broken model must never break a look ahead
            log.exception("The model failed while writing %s.", step)
            reason = "unexpected_error"
        else:
            context.setdefault("written_by", {})[step] = {"source": "model",
                                                          "model": self.model.name}
            return items
        log.warning("Model reply for %s not used (%s). Using the rules instead.", step, reason)
        context.setdefault("written_by", {})[step] = {"source": "rules", "fallback_reason": reason}
        return None

    def anticipations(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        start, end = _window(context)
        metrics = set(context["usable_metrics"])

        def usable(items: list) -> bool:
            # An empty list is a real answer here ("the week looks ordinary"), so only a reply
            # whose every entry is unusable goes to the rules.
            return not items or bool(validate_anticipations(items, metrics, start, end)[0])

        items = self._ask("anticipations", "anticipations", context, first_prompt(context),
                          ANTICIPATIONS_FORMAT, usable)
        return self.fallback.anticipations(context) if items is None else items

    def mitigation_plan(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        start, end = _window(context)

        def usable(items: list) -> bool:
            return bool(validate_plan(items, context["upcoming_calendar"], start, end)[0])

        items = self._ask("plan", "items", context, second_prompt(context), PLAN_FORMAT, usable)
        return self.fallback.mitigation_plan(context) if items is None else items

    def revise_item(self, context, item, reason_id):
        # Reuses the rule-based gap search, as the reactive agent does.
        return self.fallback.revise_item(context, item, reason_id)


def _window(context: dict[str, Any]) -> tuple[dt.date, dt.date]:
    window = context["window"]
    return (
        dt.date.fromisoformat(window["start_date"]),
        dt.date.fromisoformat(window["end_date"]),
    )


# ---------------------------------------------------------------- rule-based stand-in


def _weekday(day: str) -> str:
    return dt.date.fromisoformat(day).strftime("%A")


def _join(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def _clock_time(iso: str) -> str:
    hour, minute = int(iso[11:13]), iso[14:16]
    suffix = "AM" if hour < 12 else "PM"
    shown = hour % 12 or 12
    return f"{shown} {suffix}" if minute == "00" else f"{shown}:{minute} {suffix}"


def _hours(minutes: int) -> str:
    hours, rest = divmod(round(minutes), 60)
    if not hours:
        return f"{rest} min"
    return f"{hours}h" if not rest else f"{hours}h {rest:02d}m"


class RuleBasedProactiveAgent:
    """Deterministic anticipations and mitigations, from the day_load figures alone.

    Every claim it makes is a figure taken from the forward calendar, so the demo and the tests
    read the same way each run and the evaluation has a stable comparison arm.
    """

    # Which calendar signal threatens which routine, and the clause that says so. Steps and
    # sleep keep their own hand-written reasoning below; these six share the shape.
    EXTRA_SIGNALS: dict[str, tuple[str, str]] = {
        "active_zone_minutes": ("squeezed", "leaving little room for anything harder than a walk"),
        "workout_minutes": ("squeezed", "which is not much room for a session"),
        "calories_out": ("squeezed", "so most of the day is spent sitting"),
        "bedtime": ("late", "which could push bedtime back"),
        "wake_time": ("early", "which could mean waking up sooner than usual"),
        # Only when a day runs late and starts early: that is what makes for a short night, and
        # a short night is the one calendar-shaped thing that moves a resting heart rate.
        "resting_hr": ("short_night", "which leaves a short night in between"),
    }

    def anticipations(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        signals, load = context["signals"], {d["date"]: d for d in context["day_load"]}
        usable = set(context["usable_metrics"])
        found: list[dict[str, Any]] = []

        # Steps: days that are both heavy and short of open time leave little room to walk.
        if "steps" in usable:
            squeezed = [d for d in signals["squeezed_days"] if d in signals["heavy_days"]]
            days = squeezed or signals["busier_than_average_days"][:2]
            if days:
                worst = max(days, key=lambda d: load[d]["busy_minutes"])
                names = _join([_weekday(d) for d in days])
                reasoning = (
                    f"{names} {'is' if len(days) == 1 else 'are'} booked for "
                    f"{_hours(load[worst]['busy_minutes'])}"
                    f"{' at the busiest' if len(days) > 1 else ''}, leaving "
                    f"{_hours(load[worst]['open_minutes'])} open between 8 AM and 8 PM."
                )
                found.append({
                    "id": "ant_steps", "metric": "steps", "dates": days,
                    "reasoning": reasoning,
                    "evidence_refs": ["base_steps", *(f"load_{d}" for d in days)],
                })

        # Sleep: something that runs late, or a start before the morning is really going.
        if "sleep" in usable:
            late, early = signals["late_days"], signals["early_days"]
            days, reasoning = [], ""
            if late:
                days = late[:2]
                reasoning = (
                    f"Your calendar on {_join([_weekday(d) for d in days])} runs to "
                    f"{_clock_time(load[days[0]]['last_end'])}, which is late enough to push "
                    "bedtime back."
                )
            elif early:
                days = early[:2]
                reasoning = (
                    f"{_join([_weekday(d) for d in days])} "
                    f"{'starts' if len(days) == 1 else 'start'} at "
                    f"{_clock_time(load[days[0]]['first_start'])}, which cuts the morning short."
                )
            if days:
                found.append({
                    "id": "ant_sleep", "metric": "sleep", "dates": days,
                    "reasoning": reasoning,
                    "evidence_refs": ["base_sleep", *(f"load_{d}" for d in days)],
                })

        squeezed = [d for d in signals["squeezed_days"] if d in signals["heavy_days"]]
        families = {
            "squeezed": squeezed or signals["busier_than_average_days"][:2],
            "late": signals["late_days"][:2],
            "early": signals["early_days"][:2],
            "short_night": [d for d in signals["late_days"] if d in signals["early_days"]][:2],
        }
        for metric, (family, clause) in self.EXTRA_SIGNALS.items():
            days = families[family]
            if metric not in usable or not days:
                continue
            found.append({
                "id": f"ant_{metric}", "metric": metric, "dates": days,
                "reasoning": f"{self._signal(family, [load[d] for d in days])}, {clause}.",
                "evidence_refs": [f"base_{metric}", *(f"load_{d}" for d in days)],
            })
        return found

    @staticmethod
    def _signal(family: str, days: list[dict[str, Any]]) -> str:
        """What the calendar shows on these days: "Monday and Friday run as late as 9 PM"."""
        names, one = _join([_weekday(d["date"]) for d in days]), len(days) == 1
        if family == "late":
            last = _clock_time(max((d["last_end"] for d in days), key=lambda t: t[11:16]))
            return f"{names} runs until {last}" if one else f"{names} run as late as {last}"
        if family == "early":
            first = _clock_time(min((d["first_start"] for d in days), key=lambda t: t[11:16]))
            return f"{names} starts at {first}" if one else f"{names} start as early as {first}"
        if family == "short_night":
            return f"{names} starts early and runs late" if one else (
                f"{names} start early and run late")
        busiest = _hours(max(d["busy_minutes"] for d in days))
        return f"{names} is booked for {busiest}" if one else (
            f"{names} are booked for {busiest} at the busiest")

    def mitigation_plan(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        anticipations = {a["id"]: a for a in context.get("anticipations", [])}
        views = {f["anticipation_id"]: f for f in context.get("feedback", [])}
        planning_for = context.get("planning_for") or list(anticipations)
        first_day = context["window"]["start_date"]
        items: list[dict[str, Any]] = []

        for anticipation_id in planning_for:
            anticipation = anticipations.get(anticipation_id)
            if anticipation is None:
                continue
            view = views.get(anticipation_id, {})
            if view.get("option_id") in SKIP_OPTIONS:
                continue
            if anticipation["metric"] == "steps":
                items += self._steps_items(context, anticipation)
            elif anticipation["metric"] == "sleep":
                items += self._sleep_items(anticipation, first_day)

        if not items:
            items.append({
                "id": "keep", "date": first_day, "repeat": "daily",
                "title": "Keep your week as it is",
                "rationale": "Nothing in the days ahead needs a change right now.",
                "evidence_refs": [a["id"] for a in anticipations.values()] or ["base_steps"],
            })
        return items

    def _steps_items(self, context: dict[str, Any], anticipation: dict) -> list[dict[str, Any]]:
        """A short walk in the largest gap on each day at issue, or an untimed nudge if none fits."""
        wanted = set(anticipation["dates"])
        # date -> (how long the surrounding gap is, where the walk goes in it)
        best: dict[str, tuple[dt.timedelta, tuple[dt.datetime, dt.datetime]]] = {}
        for gap in context["free_gaps"]:
            placed = slot(gap)
            if not placed:
                continue
            date = placed[0].date().isoformat()
            if date not in wanted:
                continue
            length = dt.datetime.fromisoformat(gap["end"]) - dt.datetime.fromisoformat(gap["start"])
            previous = best.get(date)
            if previous is None or length > previous[0]:
                best[date] = (length, placed)
        items = []
        for index, (date, (_, (start, end))) in enumerate(sorted(best.items()), start=1):
            items.append({
                "id": f"walk_{index}", "date": date,
                "start": start.isoformat(), "end": end.isoformat(),
                "title": "15-minute walk between commitments",
                "rationale": f"Holds a short break open on a {_weekday(date)} that is "
                             "otherwise booked.",
                "evidence_refs": [anticipation["id"], f"load_{date}"],
            })
        if not items:
            items.append({
                "id": "walk_1", "date": anticipation["dates"][0], "repeat": "once",
                "title": "Walk one trip you’d usually ride",
                "rationale": "Your calendar leaves no open stretch that day, so this adds steps "
                             "without needing one.",
                "evidence_refs": [anticipation["id"]],
            })
        return items

    def _sleep_items(self, anticipation: dict, first_day: str) -> list[dict[str, Any]]:
        day = anticipation["dates"][0]
        return [{
            "id": "sleep", "date": first_day, "repeat": "daily",
            "title": "Set out what you need the night before",
            "rationale": f"{_weekday(day)} is the tight one, so the evenings before it carry "
                         "less to do.",
            "evidence_refs": [anticipation["id"]],
        }]

    def revise_item(self, context: dict[str, Any], item: dict[str, Any], reason_id: str):
        # The reactive agent's gap search reads `free_gaps` and `plan_items`, both of which this
        # journey's context carries, so the revise behaviour is identical across the two screens.
        return RuleBasedAgent().revise_item(context, item, reason_id)
