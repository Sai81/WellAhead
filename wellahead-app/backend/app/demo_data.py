"""Serve demo mode from a generated dataset file instead of the synthetic fixtures.

Set WELLAHEAD_DEMO_DATA to the path of a `wellahead_demo_data.json` bundle and demo mode reads
its health and calendar data from there: the dashboard, the baselines, the reactive check-in and
the proactive look ahead all see one coherent month rather than four unrelated shapes.

The deliberate edge cases in fixtures.py (`sparse`, `empty`, `denied`) are left alone, so the
dead-end paths stay testable from the demo panels while everything else runs on the dataset.

The bundle is produced by generate_demo_data.py, which also prints what each anchor date
surfaces. Pair it with WELLAHEAD_TODAY so "today" lands where the dataset expects.
"""

from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import current_app, has_app_context

from .contracts import (
    CONTEXT_METRICS,
    UNITS,
    CalendarBusy,
    CalendarRange,
    DateRange,
    HealthDay,
    HealthDays,
)

# Flask is started from backend/, but a path in .env reads naturally from wellahead-app/, so a
# relative WELLAHEAD_DEMO_DATA is resolved from there rather than the working directory.
ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=4)
def _read(path: str, stamp: float) -> dict:
    """Parsed once per file, re-read if it changes on disk (stamp is the mtime)."""
    del stamp
    return json.loads(Path(path).read_text())


def bundle() -> dict | None:
    """The loaded dataset, or None when none is configured."""
    if not has_app_context():
        return None
    path = current_app.config.get("DEMO_DATA")
    if not path:
        return None
    file = Path(path)
    if not file.is_absolute():
        file = ROOT / file
    if not file.is_file():
        current_app.logger.warning("WELLAHEAD_DEMO_DATA is not a readable file: %s", path)
        return None
    return _read(str(file), file.stat().st_mtime)


def health_days(data: dict, window: DateRange) -> HealthDays:
    """The window's days, with nulls for any date the dataset does not cover."""
    known = {day["date"]: day for day in data["health_days"]["days"]}
    present = {m for m in CONTEXT_METRICS if any(m in day for day in known.values())}
    days: list[HealthDay] = []
    day = window.start_date
    while day < window.end_date:
        found = known.get(day.isoformat())
        days.append(
            {
                "date": day.isoformat(),
                "steps": found["steps"] if found else None,
                "sleep_minutes": found["sleep_minutes"] if found else None,
                # Context measures, when the dataset has them (older bundles don't).
                **{m: (found or {}).get(m) for m in CONTEXT_METRICS if m in present},
            }
        )
        day += dt.timedelta(days=1)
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
        "context_streams": {
            metric: {
                "status": "ready",
                "usable_days": sum(d.get(metric) is not None for d in days),
                "last_success_at": None,
                "error_code": None,
            }
            for metric in CONTEXT_METRICS
            if metric in present
        },
    }


# The dataset's own event categories, folded into the handful the dashboard colours. Eleven
# separate colours would be unreadable, and several of them mean the same thing to a student.
CATEGORIES = {
    "class": "classes",
    "lab": "classes",
    "study": "study",
    "exam": "exams",
    "work": "work",
    "interview": "work",
    "exercise": "exercise",
    "travel": "life",
    "social": "life",
    "admin": "life",
    "health": "life",
}


def _labels(data: dict) -> dict[str, dict[str, str]]:
    """Start time -> {category, title}, read from the dataset's `events`.

    The busy intervals and the events are written from the same rows, so their start times match
    exactly. Only demo data carries either: freeBusy gives times and nothing else, so on a real
    calendar these keys are simply absent and the journey falls back to showing the time.
    """
    found: dict[str, dict[str, str]] = {}
    for event in data.get("events", []):
        bucket = CATEGORIES.get(event.get("category", ""))
        if not bucket:
            continue
        labels = {"category": bucket}
        if event.get("title"):
            labels["title"] = event["title"]
        found[event["start"]] = labels
    return found


def calendar_busy(data: dict, window: CalendarRange) -> CalendarBusy:
    """Every busy interval that overlaps the window, so a block crossing midnight is kept."""
    zone = ZoneInfo(window.timezone)
    opens = dt.datetime.combine(window.start_date, dt.time(), zone)
    closes = dt.datetime.combine(window.end_date, dt.time(), zone)
    labels = _labels(data)
    busy = [
        {**block, **labels.get(block["start"], {})}
        for block in [*data["calendar_past"]["busy"], *data["calendar_future"]["busy"]]
        if dt.datetime.fromisoformat(block["start"]) < closes
        and dt.datetime.fromisoformat(block["end"]) > opens
    ]
    busy.sort(key=lambda block: block["start"])
    return {
        "mode": "demo",
        "start_date": window.start_date.isoformat(),
        "end_date": window.end_date.isoformat(),
        "timezone": window.timezone,
        "status": "ready",
        "busy": busy,
        "fetched_at": None,
        "error_code": None,
    }
