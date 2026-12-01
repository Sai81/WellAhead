from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from .contracts import BusyInterval, CalendarBusy, CalendarRange
from .google_connection import clock, connection, google_client
from .provider import CALENDAR_SCOPE, GoogleClient, ProviderError, scopes_of

FREE_BUSY_URL = "https://www.googleapis.com/calendar/v3/freeBusy"


def _instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("An offset is required.")
    return parsed.astimezone(UTC)


def read_busy_intervals(client: GoogleClient, window: CalendarRange) -> list[BusyInterval]:
    zone = ZoneInfo(window.timezone)
    start = datetime.combine(window.start_date, time.min, zone)
    end = datetime.combine(window.end_date, time.min, zone)
    payload = client.request(
        "POST",
        FREE_BUSY_URL,
        json={
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "timeZone": window.timezone,
            "items": [{"id": "primary"}],
        },
    )
    calendars = payload.get("calendars")
    if not isinstance(calendars, dict) or len(calendars) != 1:
        raise ProviderError("CALENDAR_UNAVAILABLE")
    # Google can key the one primary result by its resolved calendar identifier.
    result = next(iter(calendars.values()))
    if not isinstance(result, dict) or result.get("errors"):
        raise ProviderError("CALENDAR_UNAVAILABLE")
    if not isinstance(result.get("busy"), list):
        raise ProviderError("INVALID_PROVIDER_DATA")

    intervals = []
    try:
        lower, upper = start.astimezone(UTC), end.astimezone(UTC)
        for item in result["busy"]:
            first, last = _instant(item["start"]), _instant(item["end"])
            if first >= last:
                raise ValueError
            first, last = max(first, lower), min(last, upper)
            if first < last:
                intervals.append((first, last))
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ProviderError("INVALID_PROVIDER_DATA") from None

    merged = []
    for first, last in sorted(intervals):
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
        else:
            merged.append((first, last))
    return [
        {"start": a.astimezone(zone).isoformat(), "end": b.astimezone(zone).isoformat()}
        for a, b in merged
    ]


def get_calendar_busy(user: str, start_date: date, end_date: date, timezone: str) -> CalendarBusy:
    window = CalendarRange(start_date=start_date, end_date=end_date, timezone=timezone)
    result: CalendarBusy = {
        "mode": "live",
        "start_date": str(start_date),
        "end_date": str(end_date),
        "timezone": timezone,
        "status": "unavailable",
        "error_code": None,
        "busy": None,
        "fetched_at": None,
    }
    try:
        with google_client(user) as (client, generation):
            if CALENDAR_SCOPE not in scopes_of(client.token):
                raise ProviderError("MISSING_SCOPE")
            intervals = read_busy_intervals(client, window)
        if connection(user)["generation"] != generation:
            raise ProviderError("RECONNECT_REQUIRED")
    except ProviderError as error:
        result["error_code"] = error.code.lower()
        return result
    result["status"] = "ready"
    result["busy"] = intervals
    result["fetched_at"] = clock().isoformat()
    return result
