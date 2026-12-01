from collections.abc import Callable
from datetime import date, timedelta

from .contracts import UNITS, DateRange, HealthDays, HealthStatus, HealthStream, Metric
from .db import transaction
from .google_connection import clock, database, google_client
from .google_health import get_main_sleep, get_steps, verify_link
from .provider import ACTIVITY_SCOPE, SLEEP_SCOPE, GoogleClient, ProviderError, scopes_of

HEALTH_STREAMS: dict[
    Metric, tuple[str, Callable[[GoogleClient, DateRange], dict[str, int | None]]]
] = {
    "steps": (ACTIVITY_SCOPE, get_steps),
    "sleep": (SLEEP_SCOPE, get_main_sleep),
}


def date_keys(window: DateRange) -> list[str]:
    return [
        (window.start_date + timedelta(days=index)).isoformat()
        for index in range((window.end_date - window.start_date).days)
    ]


def get_health_days(user: str, start_date: date, end_date: date) -> HealthDays:
    window = DateRange(start_date=start_date, end_date=end_date)
    keys = date_keys(window)
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT * FROM health_days WHERE user_id = ? AND day >= ? AND day < ?",
            (user, str(window.start_date), str(window.end_date)),
        ).fetchall()
        attempts = db.execute(
            "SELECT * FROM health_attempts WHERE user_id = ? AND start_date < ? AND end_date > ?",
            (user, str(window.end_date), str(window.start_date)),
        ).fetchall()
    attempts_by_metric = {row["metric"]: row for row in attempts}
    by_metric = {metric: {} for metric in HEALTH_STREAMS}
    for row in rows:
        by_metric[row["metric"]][row["day"]] = row
    streams: dict[Metric, HealthStream] = {}
    for metric, series in by_metric.items():
        attempt = attempts_by_metric.get(metric)
        error = attempt["error_code"] if attempt else None
        status: HealthStatus = "not_fetched"
        if error:
            status = "unavailable"
        elif len(series) == len(keys):
            status = "ready"
        elif series:
            status = "partial"
        streams[metric] = {
            "status": status,
            "error_code": error,
            "usable_days": sum(row["value"] is not None for row in series.values()),
            "last_success_at": min((row["fetched_at"] for row in series.values()), default=None),
        }

    def value(metric, key):
        row = by_metric[metric].get(key)
        return row["value"] if row else None

    return {
        "mode": "live",
        "start_date": str(window.start_date),
        "end_date": str(window.end_date),
        "units": UNITS,
        "days": [
            {"date": date, "steps": value("steps", date), "sleep_minutes": value("sleep", date)}
            for date in keys
        ],
        "streams": streams,
    }


def refresh_health(user: str, window: DateRange) -> HealthDays:
    started_at = clock().isoformat()
    streams = {}
    with google_client(user, health_only=True) as (client, generation):
        scopes = scopes_of(client.token)
        link_error = None
        if any(scope in scopes for scope, _ in HEALTH_STREAMS.values()):
            try:
                verify_link(client)
            except ProviderError as error:
                link_error = error.code.lower()
        for metric, (scope, fetch) in HEALTH_STREAMS.items():
            if scope not in scopes:
                streams[metric] = (None, "missing_scope")
            elif link_error:
                streams[metric] = (None, link_error)
            else:
                try:
                    streams[metric] = (fetch(client, window), None)
                except ProviderError as error:
                    streams[metric] = (None, error.code.lower())

    keys = date_keys(window)
    with transaction(database(), write=True) as db:
        current = db.execute(
            "SELECT generation FROM google_connections WHERE user_id = ?", (user,)
        ).fetchone()
        if not current or current["generation"] != generation:
            raise ProviderError("RECONNECT_REQUIRED")
        for metric, (values, error) in streams.items():
            db.execute(
                "INSERT INTO health_attempts VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id, metric) DO UPDATE SET "
                "start_date = excluded.start_date, end_date = excluded.end_date, "
                "attempted_at = excluded.attempted_at, error_code = excluded.error_code "
                "WHERE health_attempts.attempted_at <= excluded.attempted_at",
                (user, metric, str(window.start_date), str(window.end_date), started_at, error),
            )
            if values is not None:
                db.executemany(
                    "INSERT INTO health_days VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(user_id, metric, day) DO UPDATE SET "
                    "value = excluded.value, fetched_at = excluded.fetched_at "
                    "WHERE health_days.fetched_at <= excluded.fetched_at",
                    [(user, metric, day, values.get(day), started_at) for day in keys],
                )
    return get_health_days(user, window.start_date, window.end_date)
