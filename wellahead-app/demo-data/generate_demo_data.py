#!/usr/bin/env python3
"""Generate WellAhead demo and test data: one student, eight weeks, one coherent story.

The point of this dataset is that the Fitbit numbers and the calendar explain each other. Every
dip in steps or sleep has something on the calendar that accounts for it (an all-nighter before a
midterm, a Thanksgiving trip, an on-site interview with a 6:30 train, a cold), so a demo can show
the journey spotting a change *and* pointing at the reason.

Dates, as shipped:

    Oct 22 - Nov 11 2026   run-up: three steady term-time weeks, no story
    Nov 12 - Dec 09 2026   the designed month, with three disruption episodes
    Dec 10 2026            "today" (a partial day of health data)
    Dec 10 - Dec 23 2026   the fortnight ahead: finals week, then travelling home

The run-up matters. `baselines.py` reads its reference window from [today-21, today-7), so a demo
anchored at Nov 12 needs health data back to Oct 22 or `usual` comes back as None.

Usage:
    python3 generate_demo_data.py                     # writes every file beside this script
    python3 generate_demo_data.py --anchor 2026-02-04 # shift the whole story to another date
    python3 generate_demo_data.py --out ./somewhere

Shifting by a whole number of weeks keeps classes on their weekdays; anything else moves them.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import random
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

# --------------------------------------------------------------------------------------------
# The story's own dates. --anchor shifts everything; these stay the reference.
# --------------------------------------------------------------------------------------------

TODAY = dt.date(2026, 12, 10)  # the day the demo is "run on"
HEALTH_START = dt.date(2026, 10, 22)  # run-up begins
CORE_START = dt.date(2026, 11, 12)  # the month the brief asked for
AHEAD_DAYS = 14  # MAX_DAYS in proactive.py
TIMEZONE = "America/New_York"

# --------------------------------------------------------------------------------------------
# Health: the designed month, day by day. (steps, sleep_minutes); None means the tracker had
# nothing for that day. The run-up before CORE_START is generated from WEEKDAY_HEALTH below.
# --------------------------------------------------------------------------------------------

CORE_HEALTH: dict[dt.date, tuple[int | None, int | None]] = {
    # --- a steady week, so the run-up has somewhere to hand over to -------------------------
    dt.date(2026, 11, 12): (8_900, 445),
    dt.date(2026, 11, 13): (11_400, 430),
    dt.date(2026, 11, 14): (7_600, 470),
    dt.date(2026, 11, 15): (6_200, 455),
    dt.date(2026, 11, 16): (10_800, 440),
    # --- episode 1: the ECON150 midterm. Sleep collapses, steps hold up -------------------
    dt.date(2026, 11, 17): (7_300, 330),  # late library session
    dt.date(2026, 11, 18): (9_400, 165),  # all-nighter, then the midterm at 1 PM
    dt.date(2026, 11, 19): (4_100, 540),  # slept through the morning
    dt.date(2026, 11, 20): (9_800, 465),
    dt.date(2026, 11, 21): (8_100, 480),
    dt.date(2026, 11, 22): (None, None),  # tracker left at home for the weekend
    dt.date(2026, 11, 23): (10_500, 450),
    dt.date(2026, 11, 24): (9_100, 440),
    # --- episode 2: Thanksgiving at home. Steps drop, sleep lengthens ----------------------
    dt.date(2026, 11, 25): (5_200, 400),  # evening flight
    dt.date(2026, 11, 26): (6_400, 470),  # Thanksgiving, with a family walk
    dt.date(2026, 11, 27): (5_900, 505),
    dt.date(2026, 11, 28): (7_200, 480),  # long walk
    dt.date(2026, 11, 29): (4_600, 425),  # flight back
    dt.date(2026, 11, 30): (8_700, 435),
    dt.date(2026, 12, 1): (9_000, 450),
    # --- episode 3: internship interviews, then a cold ------------------------------------
    dt.date(2026, 12, 2): (6_800, 395),  # phone screen
    dt.date(2026, 12, 3): (None, 420),  # watch went uncharged; sleep still recorded
    dt.date(2026, 12, 4): (11_200, 300),  # on-site day, 6:30 AM train
    dt.date(2026, 12, 5): (7_400, 455),
    dt.date(2026, 12, 6): (6_100, 465),
    dt.date(2026, 12, 7): (2_400, 515),  # cold starts; skipped the jog
    dt.date(2026, 12, 8): (2_900, 500),
    dt.date(2026, 12, 9): (3_600, 480),
    # --- today, part-way through -----------------------------------------------------------
    dt.date(2026, 12, 10): (2_100, 470),
}

# The run-up's shape, by weekday: (steps low, steps high, sleep low, sleep high). Monday,
# Wednesday and Friday are jogging days, so they run higher.
WEEKDAY_HEALTH = {
    0: (10_200, 11_400, 430, 445),  # Mon
    1: (8_400, 9_300, 440, 455),  # Tue
    2: (10_100, 11_200, 430, 445),  # Wed
    3: (8_500, 9_400, 440, 455),  # Thu
    4: (10_000, 11_300, 425, 440),  # Fri
    5: (7_600, 8_400, 470, 485),  # Sat
    6: (5_800, 6_600, 455, 470),  # Sun
}
RUN_UP_GAPS = {dt.date(2026, 11, 2)}  # tracker on the charger all day

# --------------------------------------------------------------------------------------------
# Calendar. Every event is (start hour, start minute, end hour, end minute, title, category).
# An end hour of 24 or more runs past midnight into the next day.
# --------------------------------------------------------------------------------------------

Event = tuple[int, int, int, int, str, str]

# The ordinary term-time week, used for the run-up and for any core day with no entry below.
WEEKDAY_EVENTS: dict[int, tuple[Event, ...]] = {
    0: (  # Mon
        (6, 45, 7, 30, "Morning jog", "exercise"),
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (13, 0, 14, 20, "ECON150 Microeconomics", "class"),
    ),
    1: (  # Tue
        (9, 30, 10, 45, "MATH210 Discrete Math", "class"),
        (14, 0, 16, 50, "CS201 Lab", "lab"),
        (18, 0, 19, 30, "Robotics club", "social"),
    ),
    2: (  # Wed
        (6, 45, 7, 30, "Morning jog", "exercise"),
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (13, 0, 14, 20, "ECON150 Microeconomics", "class"),
    ),
    3: (  # Thu
        (9, 30, 10, 45, "MATH210 Discrete Math", "class"),
        (14, 0, 16, 50, "CS340 Systems Lab", "lab"),
        (17, 30, 18, 30, "Gym", "exercise"),
    ),
    4: (  # Fri
        (6, 45, 7, 30, "Morning jog", "exercise"),
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
    ),
    5: (  # Sat
        (10, 0, 14, 0, "Library desk shift", "work"),
    ),
    6: (  # Sun
        (16, 0, 18, 0, "CS201 group project", "study"),
    ),
}

# Days in the designed month that depart from the ordinary week. An empty tuple means the day was
# genuinely clear: ill, away, or nothing booked.
CORE_EVENTS: dict[dt.date, tuple[Event, ...]] = {
    # --- episode 1: the midterm -------------------------------------------------------------
    dt.date(2026, 11, 16): (
        (6, 45, 7, 30, "Morning jog", "exercise"),
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (13, 0, 14, 20, "ECON150 Microeconomics", "class"),
        (19, 0, 20, 30, "ECON150 midterm review", "study"),
    ),
    dt.date(2026, 11, 17): (
        (9, 30, 10, 45, "MATH210 Discrete Math", "class"),
        (14, 0, 16, 50, "CS201 Lab", "lab"),
        (20, 0, 23, 0, "Library study block", "study"),
    ),
    dt.date(2026, 11, 18): (
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (13, 0, 15, 0, "ECON150 MIDTERM", "exam"),
        (21, 0, 27, 0, "Library all-nighter (CS201 project)", "study"),  # runs to 3 AM
    ),
    dt.date(2026, 11, 19): (
        (9, 30, 10, 45, "MATH210 Discrete Math", "class"),
        (14, 0, 16, 50, "CS340 Systems Lab", "lab"),
    ),
    dt.date(2026, 11, 21): (
        (8, 0, 9, 30, "Campus 5K fun run", "exercise"),
        (10, 0, 14, 0, "Library desk shift", "work"),
    ),
    dt.date(2026, 11, 23): (
        (6, 45, 7, 30, "Morning jog", "exercise"),
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (13, 0, 14, 20, "ECON150 Microeconomics", "class"),
        (15, 0, 15, 30, "Advisor meeting", "admin"),
    ),
    # --- episode 2: Thanksgiving ------------------------------------------------------------
    dt.date(2026, 11, 25): (
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (16, 0, 17, 30, "Airport transfer", "travel"),
        (18, 0, 21, 0, "Flight home", "travel"),
    ),
    dt.date(2026, 11, 26): ((15, 0, 20, 0, "Thanksgiving dinner", "social"),),
    dt.date(2026, 11, 27): (),
    dt.date(2026, 11, 28): ((11, 0, 13, 0, "Family errands", "admin"),),
    dt.date(2026, 11, 29): (
        (14, 0, 17, 0, "Flight back to campus", "travel"),
        (17, 30, 19, 0, "Airport transfer", "travel"),
    ),
    # --- episode 3: interviews, then a cold -------------------------------------------------
    dt.date(2026, 12, 2): (
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (15, 0, 16, 0, "Internship phone screen", "interview"),
    ),
    dt.date(2026, 12, 3): (
        (9, 30, 10, 45, "MATH210 Discrete Math", "class"),
        (14, 0, 16, 50, "CS340 Systems Lab", "lab"),
        (20, 0, 22, 0, "Interview prep", "study"),
    ),
    dt.date(2026, 12, 4): (
        (6, 30, 9, 0, "Train to the city", "travel"),
        (10, 0, 15, 0, "On-site interviews (3 rounds)", "interview"),
        (16, 0, 18, 30, "Train back", "travel"),
    ),
    dt.date(2026, 12, 6): (),  # ill
    dt.date(2026, 12, 7): (
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (15, 30, 16, 15, "Student health centre", "health"),
    ),
    dt.date(2026, 12, 9): (
        (10, 0, 11, 50, "CS201 Data Structures", "class"),
        (13, 0, 14, 20, "ECON150 Microeconomics", "class"),
        (18, 0, 19, 30, "Finals review session", "study"),
    ),
}

# The fortnight ahead, from today. Shaped so each of the proactive journey's four signals fires
# on some day: heavy (>= 240 busy min), squeezed (< 90 min open between 8 AM and 8 PM), late
# (last commitment ends at or after 8 PM), early (first starts before 9 AM). Dec 20 is clear.
AHEAD_EVENTS: dict[dt.date, tuple[Event, ...]] = {
    dt.date(2026, 12, 10): (  # today
        (9, 30, 10, 45, "MATH210 Discrete Math", "class"),
        (14, 0, 16, 50, "CS340 Systems Lab (last)", "lab"),
        (19, 0, 21, 0, "Finals study group", "study"),
    ),
    dt.date(2026, 12, 11): (
        (7, 0, 7, 45, "Morning jog", "exercise"),
        (10, 0, 11, 50, "CS201 Data Structures (last)", "class"),
        (15, 0, 15, 30, "Advisor check-in", "admin"),
    ),
    dt.date(2026, 12, 12): (
        (10, 0, 14, 0, "Library desk shift", "work"),
        (19, 0, 21, 0, "MATH210 study group", "study"),
    ),
    dt.date(2026, 12, 13): ((9, 0, 20, 0, "Cram day - CS201 and MATH210", "study"),),
    dt.date(2026, 12, 14): (
        (8, 0, 10, 0, "FINAL: CS201 Data Structures", "exam"),
        (11, 0, 18, 0, "Study - MATH210", "study"),
    ),
    dt.date(2026, 12, 15): (
        (8, 30, 12, 0, "Study - MATH210", "study"),
        (13, 0, 15, 0, "FINAL: MATH210 Discrete Math", "exam"),
        (16, 0, 21, 0, "Study - CS340", "study"),
    ),
    dt.date(2026, 12, 16): ((9, 0, 21, 0, "Cram day - CS340 and ECON150", "study"),),
    dt.date(2026, 12, 17): (
        (8, 0, 11, 0, "FINAL: CS340 Systems Programming", "exam"),
        (19, 0, 22, 30, "End-of-term dinner", "social"),
    ),
    dt.date(2026, 12, 18): (
        (10, 0, 12, 0, "FINAL: ECON150 Microeconomics", "exam"),
        (16, 0, 18, 0, "Pack for the break", "admin"),
    ),
    dt.date(2026, 12, 19): (
        (7, 0, 8, 30, "Airport transfer", "travel"),
        (10, 0, 14, 0, "Flight home", "travel"),
    ),
    dt.date(2026, 12, 20): (),  # first day home, nothing booked
    dt.date(2026, 12, 21): (
        (10, 0, 11, 0, "Dentist", "health"),
        (18, 0, 20, 0, "Family dinner", "social"),
    ),
    dt.date(2026, 12, 22): (
        (8, 0, 9, 0, "Gym", "exercise"),
        (14, 0, 15, 0, "Internship onboarding call", "admin"),
    ),
    dt.date(2026, 12, 23): ((11, 0, 13, 0, "Holiday errands", "admin"),),
}

# What each anchor date is good for. Printed by the script and written into the README.
SCENARIOS = [
    (
        dt.date(2026, 11, 19),
        "Reactive - sleep",
        "The ECON150 midterm. Run the check-in with n=3: sleep over Nov 16-18 is far below usual "
        "and the calendar shows the 1 PM midterm with a library block running to 3 AM the night "
        "before. Steps are untouched, so only sleep should be raised.",
    ),
    (
        dt.date(2026, 11, 30),
        "Reactive - steps",
        "Thanksgiving. n=3 covers Nov 27-29, when he was at home and then flying back: steps well "
        "down, sleep slightly up, and no jogs anywhere on the calendar for five days.",
    ),
    (
        dt.date(2026, 12, 10),
        "Reactive - steps, and the proactive look ahead",
        "A cold over Dec 7-9 drops steps hard while sleep lengthens. The same anchor gives the "
        "proactive journey finals week plus the flight home across its next 14 days.",
    ),
    (
        dt.date(2026, 12, 4),
        "Reactive - no change",
        "Nothing much has moved over Dec 1-3, so the check-in should end at 'nothing to change'. "
        "Worth having: the quiet path is the one that usually goes untested.",
    ),
]


# --------------------------------------------------------------------------------------------
# Building the data
# --------------------------------------------------------------------------------------------


def days_between(start: dt.date, end: dt.date) -> list[dt.date]:
    """Every date from start up to but not including end."""
    return [start + dt.timedelta(days=n) for n in range((end - start).days)]


def build_health(shift: dt.timedelta) -> list[dict]:
    """One row per day from HEALTH_START through TODAY, run-up included."""
    jitter = random.Random(20261210)  # fixed, so re-running changes nothing
    rows = []
    for day in days_between(HEALTH_START, TODAY + dt.timedelta(days=1)):
        if day in CORE_HEALTH:
            steps, sleep = CORE_HEALTH[day]
        elif day in RUN_UP_GAPS:
            steps = sleep = None
        else:
            steps_low, steps_high, sleep_low, sleep_high = WEEKDAY_HEALTH[day.weekday()]
            steps = jitter.randrange(steps_low, steps_high + 1, 100)
            sleep = jitter.randrange(sleep_low, sleep_high + 1, 5)
        rows.append(
            {
                "date": day + shift,
                "steps": steps,
                "sleep_minutes": sleep,
                # Derived from the two the app actually reads, so they tell the same story. The
                # spec's fuller metric list wants them; nothing in the code looks at them yet.
                "resting_hr": resting_hr(steps, sleep),
                "calories_out": calories_out(steps),
                "bedtime": bedtime(sleep),
                "wake_time": wake_time(sleep),
                "active_zone_minutes": active_zone_minutes(steps),
                "workout_minutes": workout_minutes(day, steps),
                "note": health_note(day),
            }
        )
    return rows


def resting_hr(steps: int | None, sleep: int | None) -> int | None:
    """Rises when sleep is short and when he is barely moving; otherwise sits in the high 50s."""
    if steps is None and sleep is None:
        return None
    rate = 57
    if sleep is not None:
        rate += max(0, 450 - sleep) // 20  # every 20 minutes of lost sleep costs a beat
    if steps is not None and steps < 3_500:
        rate += 3  # ill, or stuck at a desk all day
    return min(rate, 74)  # keep it inside a plausible range for a fit 20-year-old


def bedtime(sleep: int | None) -> int | None:
    """Minutes after midnight of the evening before waking (11:30 PM = 1410, 1:00 AM = 1500).

    Lost sleep mostly comes off the start of the night (classes fix the alarm), so a short night
    means a late bedtime and a long one an early night.
    """
    if sleep is None:
        return None
    shift = (450 - sleep) * 0.8 if sleep < 450 else (450 - sleep) * 0.5
    return int(round((1410 + shift) / 5) * 5)


def wake_time(sleep: int | None) -> int | None:
    """Minutes after midnight of the wake date: asleep for `sleep`, plus ~20 minutes awake."""
    start = bedtime(sleep)
    return None if start is None or sleep is None else start + sleep + 20 - 1440


def active_zone_minutes(steps: int | None) -> int | None:
    """Heart-rate-zone minutes track the brisk part of the day's walking."""
    return None if steps is None else max(0, (steps - 3_000) // 220)


def workout_minutes(day: dt.date, steps: int | None) -> int | None:
    """Minutes of exercise on the calendar that day.

    Read off the same table the calendar is built from, so the two never disagree: when the
    jogging disappears over Thanksgiving and again during the cold, the workout routine drops
    with it. A day the tracker missed reports nothing rather than zero.
    """
    if steps is None:
        return None
    return sum(
        (end_h * 60 + end_m) - (start_h * 60 + start_m)
        for start_h, start_m, end_h, end_m, _title, category in events_for(day, ahead=False)
        if category == "exercise"
    )


def calories_out(steps: int | None) -> int | None:
    return None if steps is None else 1_650 + round(steps * 0.042 / 5) * 5


def health_note(day: dt.date) -> str:
    if day == TODAY:
        return "partial day (today)"
    if day < CORE_START:
        return "run-up: steady routine"
    steps, sleep = CORE_HEALTH.get(day, (0, 0))
    if steps is None and sleep is None:
        return "no data: tracker left at home"
    if steps is None:
        return "no steps: tracker uncharged"
    if day in {dt.date(2026, 11, 17), dt.date(2026, 11, 18), dt.date(2026, 11, 19)}:
        return "midterm week: short sleep, then a long recovery night"
    if dt.date(2026, 11, 25) <= day <= dt.date(2026, 11, 29):
        return "Thanksgiving at home: fewer steps"
    if day in {dt.date(2026, 12, 2), dt.date(2026, 12, 4)}:
        return "interview: early start, lots of walking"
    if dt.date(2026, 12, 7) <= day <= dt.date(2026, 12, 9):
        return "a cold: steps well down, sleeping longer"
    return ""


def events_for(day: dt.date, ahead: bool) -> tuple[Event, ...]:
    table = AHEAD_EVENTS if ahead else CORE_EVENTS
    if day in table:
        return table[day]
    return () if ahead else WEEKDAY_EVENTS[day.weekday()]


def build_events(start: dt.date, end: dt.date, shift: dt.timedelta, *, ahead: bool) -> list[dict]:
    """Flatten the event tables into rows with real timestamps, start to end (end exclusive)."""
    zone = ZoneInfo(TIMEZONE)
    rows = []
    for day in days_between(start, end):
        for start_h, start_m, end_h, end_m, title, category in events_for(day, ahead):
            shifted = day + shift
            begins = dt.datetime.combine(shifted, dt.time(start_h, start_m), zone)
            ends = dt.datetime.combine(
                shifted + dt.timedelta(days=end_h // 24),
                dt.time(end_h % 24, end_m),
                zone,
            )
            rows.append(
                {
                    "date": shifted,
                    "start": begins,
                    "end": ends,
                    "duration_min": round((ends - begins).total_seconds() / 60),
                    "title": title,
                    "category": category,
                }
            )
    return rows


# --------------------------------------------------------------------------------------------
# Writing it out
# --------------------------------------------------------------------------------------------


def write_health_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["date", "weekday", "steps", "sleep_minutes", "bedtime", "wake_time",
             "active_zone_minutes", "resting_hr", "workout_minutes", "calories_out", "note"]
        )
        for row in rows:
            writer.writerow(
                [
                    row["date"].isoformat(),
                    row["date"].strftime("%a"),
                    "" if row["steps"] is None else row["steps"],
                    "" if row["sleep_minutes"] is None else row["sleep_minutes"],
                    "" if row["bedtime"] is None else row["bedtime"],
                    "" if row["wake_time"] is None else row["wake_time"],
                    "" if row["active_zone_minutes"] is None else row["active_zone_minutes"],
                    "" if row["resting_hr"] is None else row["resting_hr"],
                    "" if row["workout_minutes"] is None else row["workout_minutes"],
                    "" if row["calories_out"] is None else row["calories_out"],
                    row["note"],
                ]
            )


def write_events_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["date", "weekday", "start_local", "end_local", "duration_min", "title", "category"]
        )
        for row in rows:
            writer.writerow(
                [
                    row["date"].isoformat(),
                    row["date"].strftime("%a"),
                    row["start"].strftime("%Y-%m-%d %H:%M"),
                    row["end"].strftime("%Y-%m-%d %H:%M"),
                    row["duration_min"],
                    row["title"],
                    row["category"],
                ]
            )


VTIMEZONE = """BEGIN:VTIMEZONE
TZID:America/New_York
BEGIN:DAYLIGHT
TZOFFSETFROM:-0500
TZOFFSETTO:-0400
TZNAME:EDT
DTSTART:19700308T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
TZNAME:EST
DTSTART:19701101T020000
RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU
END:STANDARD
END:VTIMEZONE"""


def write_ics(path: Path, rows: list[dict], name: str, stamp: dt.datetime) -> None:
    """An .ics importable into a real Google Calendar, for testing live mode end to end."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//WellAhead//Demo data//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{name}",
        f"X-WR-TIMEZONE:{TIMEZONE}",
        *VTIMEZONE.splitlines(),
    ]
    for index, row in enumerate(rows, start=1):
        local = f"{row['start']:%Y%m%dT%H%M%S}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:wellahead-demo-{index:03d}-{row['start']:%Y%m%d}@wellahead.local",
            f"DTSTAMP:{stamp:%Y%m%dT%H%M%S}Z",
            f"DTSTART;TZID={TIMEZONE}:{local}",
            f"DTEND;TZID={TIMEZONE}:{row['end']:%Y%m%dT%H%M%S}",
            f"SUMMARY:{row['title']}",
            f"CATEGORIES:{row['category'].upper()}",
            "TRANSP:OPAQUE",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    path.write_text("\r\n".join(lines) + "\r\n")


def busy_payload(rows: list[dict], start: dt.date, end: dt.date, shift: dt.timedelta) -> dict:
    """The shape app/contracts.py calls CalendarBusy: busy/free only, no titles."""
    return {
        "mode": "demo",
        "start_date": (start + shift).isoformat(),
        "end_date": (end + shift).isoformat(),
        "timezone": TIMEZONE,
        "status": "ready",
        "busy": [{"start": r["start"].isoformat(), "end": r["end"].isoformat()} for r in rows],
        "fetched_at": None,
        "error_code": None,
    }


def health_payload(rows: list[dict], shift: dt.timedelta) -> dict:
    """The shape app/contracts.py calls HealthDays. end_date is exclusive, as the API returns it."""
    days = [
        {
            "date": r["date"].isoformat(),
            "steps": r["steps"],
            "sleep_minutes": r["sleep_minutes"],
                "bedtime": r["bedtime"],
            "wake_time": r["wake_time"],
            "active_zone_minutes": r["active_zone_minutes"],
            "resting_hr": r["resting_hr"],
            "workout_minutes": r["workout_minutes"],
            "calories_out": r["calories_out"],
        }
        for r in rows
    ]
    return {
        "mode": "demo",
        "start_date": (HEALTH_START + shift).isoformat(),
        "end_date": (TODAY + dt.timedelta(days=1) + shift).isoformat(),
        "units": {
            "steps": "steps", "sleep": "minutes", "bedtime": "clock_minutes",
            "wake_time": "clock_minutes", "active_zone_minutes": "minutes",
            "resting_hr": "bpm", "workout_minutes": "minutes", "calories_out": "kcal",
        },
        "days": days,
        "streams": {
            "steps": {
                "status": "ready",
                "usable_days": sum(d["steps"] is not None for d in days),
                "last_success_at": None,
                "error_code": None,
            },
            "sleep": {
                "status": "ready",
                "usable_days": sum(d["sleep_minutes"] is not None for d in days),
                "last_success_at": None,
                "error_code": None,
            },
        },
    }


# --------------------------------------------------------------------------------------------
# Checking the story holds up
# --------------------------------------------------------------------------------------------

ACTIVE_HOURS = (8, 20)  # the hours proactive.py counts open time between
HEAVY_MINUTES, SQUEEZED_MINUTES, LATE_HOUR, EARLY_HOUR = 240, 90, 20, 9
REFERENCE_DAYS, RECENT_GAP, MIN_REFERENCE_DAYS = 14, 7, 10


def baseline(rows: list[dict], anchor: dt.date, key: str) -> float | None:
    """What baselines.py would call `usual`: the median over [anchor-21, anchor-7)."""
    end = anchor - dt.timedelta(days=RECENT_GAP)
    start = end - dt.timedelta(days=REFERENCE_DAYS)
    values = [r[key] for r in rows if start <= r["date"] < end and r[key] is not None]
    return median(values) if len(values) >= MIN_REFERENCE_DAYS else None


def recent_mean(rows: list[dict], anchor: dt.date, key: str, n: int) -> float | None:
    values = [
        r[key]
        for r in rows
        if anchor - dt.timedelta(days=n) <= r["date"] < anchor and r[key] is not None
    ]
    return sum(values) / len(values) if values else None


def day_load(events: list[dict], day: dt.date) -> dict:
    """Busy and open minutes inside active hours, the way proactive.py's day_load does it."""
    zone = ZoneInfo(TIMEZONE)
    opens = dt.datetime.combine(day, dt.time(ACTIVE_HOURS[0]), zone)
    closes = dt.datetime.combine(day, dt.time(ACTIVE_HOURS[1]), zone)
    blocks = sorted(
        (max(r["start"], opens), min(r["end"], closes))
        for r in events
        if r["start"].date() == day or r["end"].date() == day
    )
    blocks = [(s, e) for s, e in blocks if e > s]
    same_day = [r for r in events if r["date"] == day]
    busy = sum(
        (min(r["end"], closes) - max(r["start"], opens)).total_seconds() / 60
        for r in same_day
        if min(r["end"], closes) > max(r["start"], opens)
    )
    open_minutes, cursor = 0, opens
    for start, end in [*blocks, (closes, closes)]:
        open_minutes += max(0, (min(start, closes) - cursor).total_seconds() / 60)
        cursor = max(cursor, end)
    return {
        "date": day,
        "busy": round(busy),
        "open": round(open_minutes),
        "first": min((r["start"] for r in same_day), default=None),
        "last": max((r["end"] for r in same_day), default=None),
    }


def report(health: list[dict], past: list[dict], ahead: list[dict], shift: dt.timedelta) -> str:
    out = ["Anchor dates and what each one surfaces", ""]
    for anchor, label, _ in SCENARIOS:
        day = anchor + shift
        out.append(f"  {day}  {label}")
        for key, unit in (("steps", "steps"), ("sleep_minutes", "min")):
            usual = baseline(health, day, key)
            if usual is None:
                out.append(f"      {key:<13} usual: not enough data in the reference window")
                continue
            parts = []
            for n in (3, 7):
                mean = recent_mean(health, day, key, n)
                if mean is None:
                    continue
                change = (mean - usual) / usual * 100
                parts.append(f"n={n}: {mean:,.0f} ({change:+.0f}%)")
            out.append(f"      {key:<13} usual {usual:,.0f} {unit:<5} " + "   ".join(parts))
        out.append("")

    out += ["The fortnight ahead, as the proactive journey will read it", ""]
    out.append(f"      {'date':<12} {'busy':>5} {'open':>5}  signals")
    for day in days_between(TODAY + shift, TODAY + shift + dt.timedelta(days=AHEAD_DAYS)):
        load = day_load(ahead, day)
        signals = []
        if load["busy"] >= HEAVY_MINUTES:
            signals.append("heavy")
        if load["open"] < SQUEEZED_MINUTES:
            signals.append("squeezed")
        if load["last"] and load["last"].hour >= LATE_HOUR:
            signals.append("late")
        if load["first"] and load["first"].hour < EARLY_HOUR:
            signals.append("early")
        if not load["first"]:
            signals.append("clear")
        out.append(
            f"      {day.isoformat()} {day:%a} {load['busy']:>5} {load['open']:>5}  "
            + ", ".join(signals)
        )
    counts = {"heavy": 0, "squeezed": 0, "late": 0, "early": 0}
    for day in days_between(TODAY + shift, TODAY + shift + dt.timedelta(days=AHEAD_DAYS)):
        load = day_load(ahead, day)
        counts["heavy"] += load["busy"] >= HEAVY_MINUTES
        counts["squeezed"] += load["open"] < SQUEEZED_MINUTES
        counts["late"] += bool(load["last"] and load["last"].hour >= LATE_HOUR)
        counts["early"] += bool(load["first"] and load["first"].hour < EARLY_HOUR)
    out += ["", "      signal coverage: " + ", ".join(f"{k} {v}" for k, v in counts.items())]
    out += [
        "",
        f"      health rows {len(health)}, past events {len(past)}, events ahead {len(ahead)}",
    ]
    return "\n".join(out)


# --------------------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--anchor",
        type=dt.date.fromisoformat,
        default=TODAY,
        help="the date to treat as today (default 2026-12-10); whole weeks keep the weekdays",
    )
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()

    shift = args.anchor - TODAY
    if shift.days % 7:
        print(
            f"note: {shift.days} days is not a whole number of weeks, so classes will land on "
            "different weekdays than the story describes.\n"
        )

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime(2026, 12, 9, 17, 0)

    health = build_health(shift)
    past = build_events(HEALTH_START, TODAY, shift, ahead=False)
    ahead = build_events(TODAY, TODAY + dt.timedelta(days=AHEAD_DAYS), shift, ahead=True)

    write_health_csv(args.out / "fitbit_daily.csv", health)
    write_events_csv(args.out / "calendar_past.csv", past)
    write_events_csv(args.out / "calendar_future.csv", ahead)
    write_ics(args.out / "calendar_past.ics", past, "WellAhead demo - weeks past", stamp)
    write_ics(args.out / "calendar_future.ics", ahead, "WellAhead demo - fortnight ahead", stamp)

    bundle = {
        "generated_for": "WellAhead demo and test data",
        "anchor_today": (TODAY + shift).isoformat(),
        "timezone": TIMEZONE,
        "note": (
            "health_days, calendar_past and calendar_future match the shapes in "
            "backend/app/contracts.py, so they can be returned as-is from a stub provider. "
            "The calendar payloads carry busy intervals only, never titles, which is what the "
            "app itself sees. Titles live in `events`, for demo narration and for seeding a real "
            "Google Calendar from the .ics files."
        ),
        "health_days": health_payload(health, shift),
        "calendar_past": busy_payload(past, HEALTH_START, TODAY, shift),
        "calendar_future": busy_payload(
            ahead, TODAY, TODAY + dt.timedelta(days=AHEAD_DAYS), shift
        ),
        "events": [
            {
                "date": row["date"].isoformat(),
                "start": row["start"].isoformat(),
                "end": row["end"].isoformat(),
                "title": row["title"],
                "category": row["category"],
                "window": "past" if row["date"] < TODAY + shift else "ahead",
            }
            for row in [*past, *ahead]
        ],
        "scenarios": [
            {
                "anchor": (anchor + shift).isoformat(),
                "journey": label,
                "expect": note,
            }
            for anchor, label, note in SCENARIOS
        ],
    }
    (args.out / "wellahead_demo_data.json").write_text(json.dumps(bundle, indent=2) + "\n")

    print(report(health, past, ahead, shift))


if __name__ == "__main__":
    main()
