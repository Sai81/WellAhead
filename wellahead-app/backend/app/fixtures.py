from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import g, has_app_context

from . import demo_data, scenarios
from .contracts import (
    CONTEXT_METRICS,
    FIELDS,
    METRICS,
    UNITS,
    BusyInterval,
    CalendarBusy,
    CalendarRange,
    DateRange,
    HealthDay,
    HealthDays,
)

# Scenarios that exist to test a dead end. A generated dataset never overrides these, so the
# demo panels can still reach the no-history and no-calendar paths.
EDGE_CASES = {"sparse", "empty", "denied"}


def chosen_scenario() -> str | None:
    """The disruption scenario this browser picked (see scenarios.py), if any."""
    if not has_app_context():
        return None
    chosen = g.get("demo_scenario")
    return chosen if chosen in scenarios.SCENARIOS else None


def health_days(window: DateRange, today: date, *, scenario: str = "routine") -> HealthDays:
    story = chosen_scenario() if scenario not in EDGE_CASES else None
    if story:
        return scenarios.health_days(story, window, today)
    data = demo_data.bundle() if scenario not in EDGE_CASES else None
    if data:
        return demo_data.health_days(data, window)
    days: list[HealthDay] = []
    for offset in range((window.end_date - window.start_date).days):
        day = window.start_date + timedelta(days=offset)
        age = (today - day).days
        steps = None if age in {3, 10} else (4100 if age <= 7 else 6700) + (age % 3) * 200
        sleep = 385 if age == 2 else 440 + (age % 5) * 5
        if scenario == "sparse" and age not in {2, 12}:
            steps = sleep = None
        bedtime = None if sleep is None else 1410 + (age % 4) * 10
        days.append({
            "date": day.isoformat(), "steps": steps, "sleep_minutes": sleep,
            "bedtime": bedtime,
            "wake_time": None if bedtime is None else bedtime + sleep + 20 - 1440,
            "active_zone_minutes": None if steps is None else steps // 250,
            "resting_hr": None if sleep is None else 58 + age % 2,
            # Held steady on purpose: these synthetic days exist so tests can move one routine
            # at a time, and an every-third-day workout would make a flat week look disrupted.
            "workout_minutes": None if steps is None else 30,
            "calories_out": None if steps is None else 1600 + steps // 18,
        })
    return {
        "mode": "demo",
        "start_date": window.start_date.isoformat(),
        "end_date": window.end_date.isoformat(),
        "units": UNITS,
        "days": days,
        "streams": {
            metric: {
                "status": "ready",
                "usable_days": sum(d.get(FIELDS[metric]) is not None for d in days),
                "last_success_at": None,
                "error_code": None,
            }
            for metric in METRICS
        },
        "context_streams": {
            metric: {
                "status": "ready",
                "usable_days": sum(d[metric] is not None for d in days),
                "last_success_at": None,
                "error_code": None,
            }
            for metric in CONTEXT_METRICS
        },
    }


# A fortnight of commitments with a recognisable shape, for the proactive look ahead: a long
# Tuesday, a packed Wednesday that starts early and runs late, a late Thursday evening, then a
# light run of days. Keyed by days from today so the demo reads the same whenever it is run.
WEEK_AHEAD: dict[int, tuple[tuple[int, int], ...]] = {
    0: ((14, 16),),
    1: ((9, 12), (13, 17)),
    2: ((8, 12), (12, 15), (15, 19)),
    3: ((11, 12), (18, 22)),
    4: ((9, 10),),
    6: ((10, 12),),
    7: ((9, 12), (13, 16)),
    8: ((13, 14),),
    9: ((9, 11), (14, 18)),
    11: ((10, 13),),
    13: ((15, 16),),
}
# Scenarios the forward-looking journey offers. `week_ahead` is its default.
FORWARD_SCENARIOS = ("week_ahead", "busy", "empty", "denied")


def calendar_busy(window: CalendarRange, today: date, *, scenario: str = "busy") -> CalendarBusy:
    story = chosen_scenario() if scenario not in EDGE_CASES else None
    if story:
        return scenarios.calendar_busy(story, window, today)
    data = demo_data.bundle() if scenario not in EDGE_CASES else None
    if data:
        return demo_data.calendar_busy(data, window)
    timezone = ZoneInfo(window.timezone)
    tomorrow = today + timedelta(days=1)
    yesterday = today - timedelta(days=1)
    busy: list[BusyInterval] = []
    if scenario == "busy":
        for day in (yesterday, tomorrow):
            if window.start_date <= day < window.end_date:
                for start, end in ((9, 12), (13, 16)):
                    busy.append(
                        {
                            "start": datetime.combine(day, time(start), timezone).isoformat(),
                            "end": datetime.combine(day, time(end), timezone).isoformat(),
                        }
                    )
    elif scenario == "week_ahead":
        for offset, blocks in WEEK_AHEAD.items():
            day = today + timedelta(days=offset)
            if not window.start_date <= day < window.end_date:
                continue
            for start, end in blocks:
                busy.append(
                    {
                        "start": datetime.combine(day, time(start), timezone).isoformat(),
                        "end": datetime.combine(day, time(end), timezone).isoformat(),
                    }
                )
    return {
        "mode": "demo",
        "start_date": window.start_date.isoformat(),
        "end_date": window.end_date.isoformat(),
        "timezone": window.timezone,
        "status": "unavailable" if scenario == "denied" else "ready",
        "error_code": "missing_scope" if scenario == "denied" else None,
        "busy": None if scenario == "denied" else busy,
        "fetched_at": None,
    }
