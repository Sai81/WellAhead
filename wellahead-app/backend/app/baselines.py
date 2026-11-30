from datetime import date, timedelta
from statistics import median

from . import fixtures, health
from .contracts import UNITS, DateRange, Metric
from .db import transaction
from .google_connection import database

RECENT_DAYS = 7
REFERENCE_DAYS = 14
MIN_REFERENCE_DAYS = 10
FIELDS = {"steps": "steps", "sleep": "sleep_minutes"}


def baseline_settings(user_id: str, today: date, *, mode: str, scenario: str = "routine") -> dict:
    end = today - timedelta(days=RECENT_DAYS)
    window = DateRange(start_date=end - timedelta(days=REFERENCE_DAYS), end_date=end)
    snapshot = (
        fixtures.health_days(window, today, scenario=scenario)
        if mode == "demo"
        else health.health_days(user_id, window.start_date, window.end_date)
    )
    with transaction(database()) as db:
        goals = dict(
            db.execute("SELECT metric, value FROM goals WHERE user_id = ?", (user_id,)).fetchall()
        )
    results = []
    for metric, field in FIELDS.items():
        values = [day[field] for day in snapshot["days"] if day[field] is not None]
        results.append(
            {
                "metric": metric,
                "unit": UNITS[metric],
                "usual": median(values) if len(values) >= MIN_REFERENCE_DAYS else None,
                "goal": goals.get(metric),
                "usable_days": len(values),
                "required_days": MIN_REFERENCE_DAYS,
                "source_status": snapshot["streams"][metric]["status"],
                "last_success_at": snapshot["streams"][metric]["last_success_at"],
            }
        )
    return {
        "mode": mode,
        "start_date": str(window.start_date),
        "end_date": str(window.end_date),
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
