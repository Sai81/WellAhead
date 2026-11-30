from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .contracts import (
    UNITS,
    BusyInterval,
    CalendarBusy,
    CalendarRange,
    DateRange,
    HealthDay,
    HealthDays,
)


def health_days(window: DateRange, today: date, *, scenario: str = "routine") -> HealthDays:
    days: list[HealthDay] = []
    for offset in range((window.end_date - window.start_date).days):
        day = window.start_date + timedelta(days=offset)
        age = (today - day).days
        steps = None if age in {3, 10} else (4100 if age <= 7 else 6700) + (age % 3) * 200
        sleep = 385 if age == 2 else 440 + (age % 5) * 5
        if scenario == "sparse" and age not in {2, 12}:
            steps = sleep = None
        days.append({"date": day.isoformat(), "steps": steps, "sleep_minutes": sleep})
    return {
        "mode": "demo",
        "start_date": window.start_date.isoformat(),
        "end_date": window.end_date.isoformat(),
        "units": UNITS,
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


def calendar_busy(window: CalendarRange, today: date, *, scenario: str = "busy") -> CalendarBusy:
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
