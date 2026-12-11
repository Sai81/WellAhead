"""Disruption scenarios for demo mode: pick one and the whole app runs on it.

Each scenario is six weeks of a steady routine followed by one disruption over the last five
completed days (ages 1-5, so a 7-day check-in sees five disrupted days and a 3-day one sees
three), plus a fortnight of calendar ahead. Health numbers and calendar agree with each other, so
the check-in can spot a change *and* the calendar shows what's behind it.

Everything is derived from the date, so a scenario reads the same whenever it is run and needs
no file. The chosen scenario is stored per browser session (see `/api/v1/demo/scenario`), and
fixtures.py hands over to this module whenever one is set. Edge cases (sparse history, calendar
denied) stay in fixtures.py.
"""

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from .contracts import (
    CONTEXT_METRICS,
    FIELDS,
    METRICS,
    UNITS,
    BusyInterval,
    CalendarBusy,
    CalendarRange,
    DateRange,
    HealthDays,
)

DISRUPTED_AGES = range(1, 6)  # the five completed days before today


@dataclass(frozen=True)
class Scenario:
    name: str
    summary: str  # what the disruption is, as a student would describe it
    expect: str  # what each journey should surface, for whoever is running the demo


SCENARIOS: dict[str, Scenario] = {
    "steady": Scenario(
        "Steady week",
        "Nothing out of the ordinary.",
        "Back on track ends at “looks steady”. The quiet path is worth showing too.",
    ),
    "exam_crunch": Scenario(
        "Exam crunch",
        "Midterms: late-night study blocks and an early exam.",
        "Sleep is flagged (shorter) and bedtime is about two hours later. Steps barely move. "
        "Study blocks run past midnight on the calendar.",
    ),
    "packed_week": Scenario(
        "Back-to-back week",
        "Classes, a shift and group work fill every weekday.",
        "Steps are flagged (well down) and Active Zone Minutes drop with no jogs. Sleep holds. "
        "Weekdays are booked almost 8 AM to 7 PM.",
    ),
    "watch_off": Scenario(
        "Watch left off",
        "The tracker was charging or left at home for most of the week.",
        "Three days have no record and two show very few steps, so steps are flagged with "
        "missing days. Answer “Watch was off” to see activity suggestions deferred.",
    ),
    "unwell": Scenario(
        "Under the weather",
        "A cold: jogs cancelled, lots of rest.",
        "Steps are flagged (far down) and sleep runs long. Resting heart rate is a few beats "
        "up, as context only. Answer “Feeling unwell” to see the safety exit.",
    ),
    "late_nights": Scenario(
        "Late nights out",
        "A run of evenings out with friends.",
        "Sleep is flagged (shorter) with bedtime well after 1 AM. The calendar shows evening "
        "plans, not study. Compare with Exam crunch: same symptom, different reason.",
    ),
}

# The routine, by weekday (0 = Monday): (start hour, end hour, category). Hours past 24 run into
# the next morning.
ROUTINE: dict[int, tuple[tuple[float, float, str], ...]] = {
    0: ((7, 7.75, "exercise"), (10, 12, "classes"), (14, 16, "study")),
    1: ((13, 15, "classes"), (16, 17.5, "study")),
    2: ((7, 7.75, "exercise"), (10, 12, "classes"), (14, 15.5, "classes")),
    3: ((13, 15, "classes"), (17, 20, "work")),
    4: ((10, 12, "classes"), (19, 21, "life")),
    5: ((9, 9.75, "exercise"), (12, 14, "life")),
    6: ((15, 17, "study"),),
}

EXTRA: dict[str, dict[int, tuple[tuple[float, float, str], ...]]] = {
    # Keyed by age (days before today; negative = days ahead).
    "exam_crunch": {
        5: ((19, 25.5, "study"),),
        4: ((18, 26, "study"),),
        3: ((9, 11, "exams"), (20, 26.5, "study")),
        2: ((8.5, 10.5, "exams"), (19, 25, "study")),
        1: ((14, 18, "study"),),
        -1: ((9, 11, "exams"), (18, 22, "study")),
        -3: ((13, 15, "exams"),),
    },
    "packed_week": {
        age: ((8, 10, "classes"), (12, 13.5, "work"), (13.5, 16, "study"), (16, 19, "work"))
        for age in (5, 4, 3, 2, 1, 0, -1, -2)
    },
    "late_nights": {
        5: ((20, 25.5, "life"),),
        4: ((21, 26, "life"),),
        3: ((19.5, 25, "life"),),
        2: ((21, 26.5, "life"),),
    },
    "unwell": {3: ((11, 11.75, "life"),)},
}
# Routine blocks a scenario drops on its disrupted days.
DROPS: dict[str, set[str]] = {
    "packed_week": {"exercise", "life"},
    "unwell": {"exercise", "classes", "work", "life"},
    "exam_crunch": {"exercise"},
}


def _wobble(day: dt.date, size: int) -> int:
    """A small, repeatable day-to-day variation in [-size, size]."""
    return ((day.toordinal() * 37) % (2 * size + 1)) - size


def _routine_day(day: dt.date) -> dict[str, int]:
    weekend = day.weekday() >= 5
    jog = day.weekday() in (0, 2, 5)
    sleep = 450 + _wobble(day, 12)
    bedtime = 1410 + _wobble(day, 15) + (30 if weekend else 0)  # about 11:30 PM
    return {
        "steps": (6900 if weekend else 8400) + _wobble(day, 6) * 120 + (1500 if jog else 0),
        "sleep_minutes": sleep,
        "bedtime": bedtime,
        "wake_time": bedtime + sleep + 20 - 1440,
        "active_zone_minutes": (42 if jog else 18) + _wobble(day, 4),
        "resting_hr": 58 + _wobble(day, 1),
        # The jogging days are the workout days, so this routine and the calendar agree.
        "workout_minutes": 45 if jog else 0,
        # Recomputed from the scenario's final step count in day_values, since several
        # scenarios move steps after this baseline day is built.
        "calories_out": 0,
    }


def _with_calories(values: dict[str, int | None]) -> dict[str, int | None]:
    """Calories track the day's steps, so a scenario that moves steps moves these with it."""
    steps = values.get("steps")
    values["calories_out"] = None if steps is None else 1600 + steps // 18
    return values


def day_values(scenario: str, day: dt.date, today: dt.date) -> dict[str, int | None]:
    values: dict[str, int | None] = dict(_routine_day(day))
    age = (today - day).days
    if age not in DISRUPTED_AGES:
        return _with_calories(values)
    i = 5 - age  # 0 on the first disrupted day
    if scenario == "exam_crunch":
        values["workout_minutes"] = 0
        values["sleep_minutes"] = (330, 300, 345, 315, 380)[i]
        values["bedtime"] = (1530, 1575, 1600, 1545, 1500)[i]  # 1:30 AM to 2:40 AM
        values["steps"] = int(values["steps"] * 0.92)
        values["active_zone_minutes"] = 9 + i
    elif scenario == "packed_week":
        values["workout_minutes"] = 0
        values["steps"] = (4300, 4700, 3900, 4500, 5100)[i]
        values["active_zone_minutes"] = (6, 4, 8, 5, 7)[i]
    elif scenario == "watch_off":
        if i in (1, 2, 3):
            return {key: None for key in values}
        values["steps"] = (1900, 0, 0, 0, 2300)[i]
        values["active_zone_minutes"] = 2
    elif scenario == "unwell":
        values["workout_minutes"] = 0
        values["steps"] = (2600, 2100, 3000, 3400, 4200)[i]
        values["sleep_minutes"] = (560, 590, 545, 520, 500)[i]
        values["bedtime"] = 1350 + i * 10  # earlier nights
        values["active_zone_minutes"] = 0
        values["resting_hr"] = (63, 65, 64, 62, 61)[i]
    elif scenario == "late_nights":
        values["sleep_minutes"] = (365, 350, 375, 345, 420)[i]
        values["workout_minutes"] = 0
        values["bedtime"] = (1545, 1575, 1530, 1590, 1440)[i]
        values["steps"] = values["steps"] + 900
    if values["sleep_minutes"] is not None and values["bedtime"] is not None:
        values["wake_time"] = values["bedtime"] + values["sleep_minutes"] + 20 - 1440
    return _with_calories(values)

def day_blocks(scenario: str, day: dt.date, today: dt.date) -> list[tuple[float, float, str]]:
    """Blocks that start on `day`."""
    age = (today - day).days
    disrupted = age in DISRUPTED_AGES or (scenario == "packed_week" and age in (0, -1, -2))
    drop = DROPS.get(scenario, set()) if disrupted else set()
    extra = EXTRA.get(scenario, {}).get(age, ())
    # An extra block replaces any routine block it overlaps, so no hour is booked twice.
    blocks = [
        b for b in ROUTINE[day.weekday()]
        if b[2] not in drop and not any(b[0] < end and start < b[1] for start, end, _ in extra)
    ]
    return sorted([*blocks, *extra])


def _streams(days: list[dict], keys) -> dict:
    return {
        key: {
            "status": "ready",
            "usable_days": sum(d.get(field) is not None for d in days),
            "last_success_at": None,
            "error_code": None,
        }
        for key, field in keys
    }


def health_days(scenario: str, window: DateRange, today: dt.date) -> HealthDays:
    days = []
    for offset in range((window.end_date - window.start_date).days):
        day = window.start_date + dt.timedelta(days=offset)
        days.append({"date": day.isoformat(), **day_values(scenario, day, today)})
    return {
        "mode": "demo",
        "start_date": window.start_date.isoformat(),
        "end_date": window.end_date.isoformat(),
        "units": UNITS,
        "days": days,
        "streams": _streams(days, [(m, FIELDS[m]) for m in METRICS]),
        "context_streams": _streams(days, [(m, FIELDS[m]) for m in CONTEXT_METRICS]),
    }


def calendar_busy(scenario: str, window: CalendarRange, today: dt.date) -> CalendarBusy:
    zone = ZoneInfo(window.timezone)
    opens = dt.datetime.combine(window.start_date, dt.time(), zone)
    closes = dt.datetime.combine(window.end_date, dt.time(), zone)
    busy: list[BusyInterval] = []
    # Start a day early so a block running past midnight into the window is kept.
    day = window.start_date - dt.timedelta(days=1)
    while day < window.end_date:
        midnight = dt.datetime.combine(day, dt.time(), zone)
        for start, end, category in day_blocks(scenario, day, today):
            begins = midnight + dt.timedelta(hours=start)
            ends = midnight + dt.timedelta(hours=end)
            if begins < closes and ends > opens:
                busy.append({"start": begins.isoformat(), "end": ends.isoformat(),
                             "category": category})  # type: ignore[typeddict-item]
        day += dt.timedelta(days=1)
    return {
        "mode": "demo",
        "start_date": window.start_date.isoformat(),
        "end_date": window.end_date.isoformat(),
        "timezone": window.timezone,
        "status": "ready",
        "error_code": None,
        "busy": busy,
        "fetched_at": None,
    }
