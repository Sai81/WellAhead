"""The demo calendar combines fixture data and events from plans the user started."""

from datetime import date, datetime, time
from sqlite3 import Connection
from zoneinfo import ZoneInfo

from . import fixtures
from .contracts import BusyInterval, CalendarBusy, CalendarRange
from .db import transaction
from .google_connection import database


def scheduled_intervals(
    db: Connection, user: str, window: CalendarRange
) -> list[BusyInterval]:
    zone = ZoneInfo(window.timezone)
    begins = datetime.combine(window.start_date, time.min, zone).timestamp()
    ends = datetime.combine(window.end_date, time.min, zone).timestamp()
    return [
        {
            "start": datetime.fromtimestamp(row["starts_at"], zone).isoformat(),
            "end": datetime.fromtimestamp(row["ends_at"], zone).isoformat(),
            "title": row["title"],
            "source": "wellahead",
        }
        for row in db.execute(
            "SELECT title, starts_at, ends_at FROM demo_calendar_events "
            "WHERE user_id = ? AND starts_at < ? AND ends_at > ? ORDER BY starts_at, item_id",
            (user, ends, begins),
        )
    ]


def get_busy(user: str, window: CalendarRange, today: date, *, scenario: str) -> CalendarBusy:
    calendar = fixtures.calendar_busy(window, today, scenario=scenario)
    if calendar["busy"] is not None:
        with transaction(database()) as db:
            scheduled = scheduled_intervals(db, user, window)
        calendar["busy"] = sorted(
            [*calendar["busy"], *scheduled], key=lambda block: datetime.fromisoformat(block["start"])
        )
    return calendar


def add_events(db: Connection, user: str, session_id: str, items: list[dict]) -> int:
    rows = [
        (
            user, session_id, item["id"], item["title"],
            datetime.fromisoformat(item["start"]).timestamp(),
            datetime.fromisoformat(item["end"]).timestamp(),
        )
        for item in items if item["start"] and item["end"]
    ]
    db.executemany("INSERT INTO demo_calendar_events VALUES (?, ?, ?, ?, ?, ?)", rows)
    return len(rows)
