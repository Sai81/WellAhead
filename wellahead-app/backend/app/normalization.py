"""Google wire formats are parsed here; downstream services use civil dates."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from .provider import SOURCE_FAMILY, ProviderError


def invalid() -> ProviderError:
    return ProviderError("INVALID_PROVIDER_DATA", "Provider returned an unsupported record shape.")


def civil_date(value: dict) -> date:
    try:
        value = value["date"]
        return date(value["year"], value["month"], value["day"])
    except (KeyError, TypeError, ValueError):
        raise invalid() from None


def nonnegative_int(value) -> int | None:
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
        if isinstance(value, bool) or not parsed.is_finite() or parsed < 0 or parsed != int(parsed):
            raise ValueError
        return int(parsed)
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        raise invalid() from None


def normalize_steps(points: list[dict], start: date, end: date) -> list[dict]:
    days = {}
    for point in points:
        day = civil_date(point.get("civilStartTime", {}))
        if not start <= day < end or day in days:
            raise invalid()
        steps = point.get("steps", {})
        if not isinstance(steps, dict):
            raise invalid()
        value = nonnegative_int(steps.get("countSum"))
        days[day] = value
    # Explicit missing dates are useful to UI and never become zero.
    return [
        {
            "date": (day := start + timedelta(days=n)).isoformat(),
            "metric": "recorded_steps",
            "value": days.get(day),
            "unit": "steps",
            "status": "observed" if days.get(day) is not None else "missing",
            "wear_coverage": "unknown",
            "provisional": False,
            "source": "google_health",
            "source_family": SOURCE_FAMILY,
        }
        for n in range((end - start).days)
    ]


def _timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError
        return parsed
    except (AttributeError, TypeError, ValueError):
        raise invalid() from None


def _offset(value: str) -> timedelta:
    try:
        if not value.endswith("s"):
            raise ValueError
        seconds = Decimal(value[:-1])
        if not seconds.is_finite() or abs(seconds) > 24 * 3600:
            raise ValueError
        return timedelta(seconds=float(seconds))
    except (AttributeError, TypeError, ValueError, InvalidOperation, OverflowError):
        raise invalid() from None


def normalize_sleep(point: dict) -> dict:
    try:
        sleep = point["sleep"]
        interval = sleep["interval"]
        start, end = _timestamp(interval["startTime"]), _timestamp(interval["endTime"])
        if end <= start:
            raise invalid()
        _offset(interval["startUtcOffset"])
        offset = _offset(interval["endUtcOffset"])
        wake = (
            civil_date(interval["civilEndTime"])
            if interval.get("civilEndTime")
            else (end.astimezone(UTC) + offset).date()
        )
        metadata = sleep.get("metadata", {})
        processed = metadata.get("processed", False)
        if not all(
            isinstance(metadata.get(field, False), bool)
            for field in ("processed", "mainSleep", "nap")
        ):
            raise invalid()
        value = nonnegative_int(sleep.get("summary", {}).get("minutesAsleep"))
        # Never calculate asleep time from the bounding interval.
        return {
            "provider_key": point.get("dataPointName") or metadata.get("externalId"),
            "wake_date": wake.isoformat(),
            "date": wake.isoformat(),
            "start_time": start.astimezone(UTC).isoformat(),
            "end_time": end.astimezone(UTC).isoformat(),
            "start_utc_offset": interval["startUtcOffset"],
            "end_utc_offset": interval["endUtcOffset"],
            "main_sleep": metadata.get("mainSleep", False),
            "nap": metadata.get("nap", False),
            "minutes_asleep": value,
            "value": value,
            "status": "processing"
            if not processed
            else ("observed" if value is not None else "missing"),
            "source": "google_health",
            "source_family": SOURCE_FAMILY,
        }
    except (KeyError, TypeError, AttributeError):
        raise invalid() from None
