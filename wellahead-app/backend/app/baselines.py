from datetime import date, timedelta
from statistics import fmean

from . import fixtures, health
from .contracts import (
    FIELDS,
    METRICS,
    UNITS,
    DateRange,
    Metric,
    Mode,
    ReferenceSettings,
    RoutineMetric,
)
from .db import transaction
from .google_connection import database

RECENT_DAYS = 7
REFERENCE_DAYS = 14
MIN_REFERENCE_DAYS = 10
# The windows the dashboard offers. A shorter window follows a change sooner but is noisier.
REFERENCE_CHOICES = (7, 14)


def required_days(reference_days: int) -> int:
    """How many recorded days a window needs before `usual` means anything.

    Held at the same proportion as the 14-day default's 10, so a 7-day window asks for 5
    rather than an impossible 10.
    """
    return max(3, round(reference_days * MIN_REFERENCE_DAYS / REFERENCE_DAYS))


def baseline_settings(
    user_id: str,
    today: date,
    *,
    mode: Mode,
    scenario: str = "routine",
    reference_days: int = REFERENCE_DAYS,
) -> ReferenceSettings:
    needed = required_days(reference_days)
    end = today - timedelta(days=RECENT_DAYS)
    window = DateRange(start_date=end - timedelta(days=reference_days), end_date=end)
    snapshot = (
        fixtures.health_days(window, today, scenario=scenario)
        if mode == "demo"
        else health.get_health_days(user_id, window.start_date, window.end_date)
    )
    with transaction(database()) as db:
        goals = dict(
            db.execute("SELECT metric, value FROM goals WHERE user_id = ?", (user_id,)).fetchall()
        )
    results: list[RoutineMetric] = []
    missing = {"status": "not_fetched", "usable_days": 0, "last_success_at": None}
    for metric in METRICS:
        field = FIELDS[metric]
        values = [
            day[field] for day in snapshot["days"]
            if day.get(field) is not None  # a metric the source lacks is absent, never zero
        ]
        stream = snapshot["streams"].get(metric, missing)
        results.append(
            {
                "metric": metric,
                "unit": UNITS[metric],
                "usual": round(fmean(values), 1) if len(values) >= needed else None,
                "goal": goals.get(metric),
                "usable_days": len(values),
                "required_days": needed,
                "source_status": stream["status"],
                "last_success_at": stream["last_success_at"],
            }
        )
    return {
        "mode": mode,
        "start_date": str(window.start_date),
        "end_date": str(window.end_date),
        "reference_days": reference_days,
        "metrics": results,
    }


def set_goal(user_id: str, metric: Metric, value: int | None) -> None:
    with transaction(database(), write=True) as db:
        if value is None:
            db.execute("DELETE FROM goals WHERE user_id = ? AND metric = ?", (user_id, metric))
        else:
            db.execute(
                "INSERT INTO goals VALUES (?, ?, ?) "
                "ON CONFLICT(user_id, metric) DO UPDATE SET value = excluded.value",
                (user_id, metric, value),
            )
