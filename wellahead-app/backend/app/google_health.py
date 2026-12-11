from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from .contracts import DateRange
from .normalization import (
    _offset,
    _timestamp,
    civil_date,
    invalid,
    nonnegative_int,
    normalize_sleep,
    normalize_steps,
)
from .provider import SOURCE_FAMILY, GoogleClient, ProviderError, records_from_pages

BASE = "https://health.googleapis.com/v4/users/me"


def verify_link(client: GoogleClient) -> None:
    identity = client.request("GET", f"{BASE}/identity")
    if not isinstance(identity.get("healthUserId"), str) or not identity["healthUserId"]:
        raise ProviderError("INVALID_PROVIDER_DATA")


def get_steps(client: GoogleClient, window: DateRange) -> dict[str, int | None]:
    def civil(day: date) -> dict:
        return {"date": {"year": day.year, "month": day.month, "day": day.day}, "time": {}}

    body = {
        "range": {"start": civil(window.start_date), "end": civil(window.end_date)},
        "windowSizeDays": 1,
        "dataSourceFamily": SOURCE_FAMILY,
    }

    def fetch(token):
        request = {**body, "pageToken": token} if token else body
        return client.request(
            "POST", f"{BASE}/dataTypes/steps/dataPoints:dailyRollUp", json=request
        )

    rows = normalize_steps(
        list(records_from_pages(fetch, "rollupDataPoints")), window.start_date, window.end_date
    )
    return {row["date"]: row["value"] for row in rows}


def _clock_minutes(utc_iso: str, offset: str, anchor: date) -> int:
    """Minutes from local midnight at the start of `anchor` to the given instant."""
    local = datetime.fromisoformat(utc_iso) + _offset(offset)
    midnight = datetime.combine(anchor, datetime.min.time(), tzinfo=local.tzinfo)
    return int((local - midnight).total_seconds() // 60)


def get_sleep(client: GoogleClient, window: DateRange) -> dict[str, dict[str, int | None]]:
    """Main sleep per wake date, with its bedtime and wake time, from one set of requests.

    Bedtime is minutes after midnight of the evening before the wake date (11:30 PM = 1410,
    1:10 AM = 1510), wake time minutes after midnight of the wake date. Both come from the same
    session as the minutes asleep, so they never disagree about which night it was.
    """
    params = {
        "filter": (
            f'sleep.interval.civil_end_time >= "{window.start_date}" '
            f'AND sleep.interval.civil_end_time < "{window.end_date}"'
        ),
        "pageSize": 25,
        "dataSourceFamily": SOURCE_FAMILY,
    }

    def fetch(token):
        query = {**params, "pageToken": token} if token else params
        return client.request("GET", f"{BASE}/dataTypes/sleep/dataPoints:reconcile", params=query)

    daily: dict[str, int | None] = {}
    bedtime: dict[str, int | None] = {}
    wake: dict[str, int | None] = {}
    seen = set()
    for point in records_from_pages(fetch, "dataPoints"):
        parsed = normalize_sleep(point)
        day = parsed["wake_date"]
        if not window.start_date <= date.fromisoformat(day) < window.end_date:
            raise ProviderError("INVALID_PROVIDER_DATA")
        key = (parsed["provider_key"] or parsed["start_time"], parsed["end_time"])
        if key in seen:
            raise ProviderError("INVALID_PROVIDER_DATA")
        seen.add(key)
        if not parsed["main_sleep"] or parsed["nap"]:
            continue
        if day in daily:
            raise ProviderError("INVALID_PROVIDER_DATA", "More than one main sleep was returned.")
        observed = parsed["status"] == "observed"
        daily[day] = parsed["value"] if observed else None
        wake_date = date.fromisoformat(day)
        starts = _clock_minutes(
            parsed["start_time"], parsed["start_utc_offset"], wake_date - timedelta(days=1)
        )
        ends = _clock_minutes(parsed["end_time"], parsed["end_utc_offset"], wake_date)
        # A session starting before noon the day before isn't a night's sleep; leave it out.
        bedtime[day] = starts if observed and starts >= 720 else None
        wake[day] = ends if observed and ends >= 0 else None
    return {"sleep": daily, "bedtime": bedtime, "wake_time": wake}


def get_main_sleep(client: GoogleClient, window: DateRange) -> dict[str, int | None]:
    return get_sleep(client, window)["sleep"]


def get_active_zone_minutes(client: GoogleClient, window: DateRange) -> dict[str, int | None]:
    """Daily Active Zone Minutes: fat-burn, cardio and peak zones added together.

    Uses the same activity scope as steps. A day with no roll-up stays missing, never zero.
    """

    def civil(day: date) -> dict:
        return {"date": {"year": day.year, "month": day.month, "day": day.day}, "time": {}}

    body = {
        "range": {"start": civil(window.start_date), "end": civil(window.end_date)},
        "windowSizeDays": 1,
        "dataSourceFamily": SOURCE_FAMILY,
    }

    def fetch(token):
        request = {**body, "pageToken": token} if token else body
        return client.request(
            "POST", f"{BASE}/dataTypes/active-zone-minutes/dataPoints:dailyRollUp", json=request
        )

    days: dict[str, int | None] = {}
    for point in records_from_pages(fetch, "rollupDataPoints"):
        day = civil_date(point.get("civilStartTime", {}))
        if not window.start_date <= day < window.end_date or day.isoformat() in days:
            raise invalid()
        value = point.get("activeZoneMinutes")
        if not isinstance(value, dict):
            raise invalid()
        zones = [
            nonnegative_int(value.get(field))
            for field in ("sumInFatBurnHeartZone", "sumInCardioHeartZone", "sumInPeakHeartZone")
        ]
        known = [zone for zone in zones if zone is not None]
        days[day.isoformat()] = sum(known) if known else None
    return days


def _worn_days(client: GoogleClient, window: DateRange) -> set[str]:
    """Days the watch was on, going by whether it counted any steps."""
    return {day for day, steps in get_steps(client, window).items() if steps}


def get_workout_minutes(client: GoogleClient, window: DateRange) -> dict[str, int | None]:
    """Minutes of recorded workouts per day, pauses left out.

    Google lists workouts, not rest days. A day with steps and no workout is a real zero; a day
    without steps stays missing, because the watch may have been off during a workout.
    """
    params = {
        "filter": (
            f'exercise.interval.civil_start_time >= "{window.start_date}" '
            f'AND exercise.interval.civil_start_time < "{window.end_date}"'
        ),
        "pageSize": 25,
        "dataSourceFamily": SOURCE_FAMILY,
    }

    def fetch(token):
        query = {**params, "pageToken": token} if token else params
        return client.request(
            "GET", f"{BASE}/dataTypes/exercise/dataPoints:reconcile", params=query
        )

    active: dict[str, timedelta] = {}
    for point in records_from_pages(fetch, "dataPoints"):
        try:
            exercise = point["exercise"]
            interval = exercise["interval"]
            started = _timestamp(interval["startTime"])
            day = (started.astimezone(UTC) + _offset(interval["startUtcOffset"])).date()
            length = (
                _offset(exercise["activeDuration"])
                if "activeDuration" in exercise
                else _timestamp(interval["endTime"]) - started
            )
        except (KeyError, TypeError):
            raise invalid() from None
        if length < timedelta(0) or not window.start_date <= day < window.end_date:
            raise invalid()
        active[day.isoformat()] = active.get(day.isoformat(), timedelta(0)) + length
    return {
        day: round(active.get(day, timedelta(0)).total_seconds() / 60)
        for day in _worn_days(client, window) | active.keys()
    }


# Google caps a total-calories daily roll-up at 14 days per request.
CALORIE_DAYS = 14


def get_calories_out(client: GoogleClient, window: DateRange) -> dict[str, int | None]:
    """Calories burnt per day, in whole kilocalories.

    Google estimates resting calories even with the watch in a drawer, which would read as a quiet
    day. Only days the watch was worn are kept.
    """

    def civil(day: date) -> dict:
        return {"date": {"year": day.year, "month": day.month, "day": day.day}, "time": {}}

    days: dict[str, int | None] = {}
    start = window.start_date
    while start < window.end_date:
        end = min(start + timedelta(days=CALORIE_DAYS), window.end_date)
        body = {
            "range": {"start": civil(start), "end": civil(end)},
            "windowSizeDays": 1,
            "dataSourceFamily": SOURCE_FAMILY,
        }

        def fetch(token, body=body):
            request = {**body, "pageToken": token} if token else body
            return client.request(
                "POST", f"{BASE}/dataTypes/total-calories/dataPoints:dailyRollUp", json=request
            )

        for point in records_from_pages(fetch, "rollupDataPoints"):
            day = civil_date(point.get("civilStartTime", {}))
            value = point.get("totalCalories")
            if (
                not start <= day < end
                or day.isoformat() in days
                or not isinstance(value, dict)
            ):
                raise invalid()
            days[day.isoformat()] = _rounded(value.get("kcalSum"))
        start = end
    worn = _worn_days(client, window)
    return {day: kcal for day, kcal in days.items() if day in worn}


def _rounded(value) -> int | None:
    """A non-negative decimal as a whole number."""
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
        if isinstance(value, bool) or not parsed.is_finite() or parsed < 0:
            raise ValueError
        return int(parsed.to_integral_value())
    except (ValueError, InvalidOperation):
        raise invalid() from None


def get_resting_hr(client: GoogleClient, window: DateRange) -> dict[str, int | None]:
    """Fitbit's resting heart rate per day, in beats per minute. Needs HEART_RATE_SCOPE."""
    params = {
        "filter": (
            f'daily_resting_heart_rate.date >= "{window.start_date}" '
            f'AND daily_resting_heart_rate.date < "{window.end_date}"'
        ),
        "pageSize": 100,
        "dataSourceFamily": SOURCE_FAMILY,
    }

    def fetch(token):
        query = {**params, "pageToken": token} if token else params
        return client.request(
            "GET", f"{BASE}/dataTypes/daily-resting-heart-rate/dataPoints:reconcile", params=query
        )

    days: dict[str, int | None] = {}
    for point in records_from_pages(fetch, "dataPoints"):
        value = point.get("dailyRestingHeartRate")
        if not isinstance(value, dict):
            raise invalid()
        day = civil_date(value)
        if not window.start_date <= day < window.end_date or day.isoformat() in days:
            raise invalid()
        days[day.isoformat()] = nonnegative_int(value.get("beatsPerMinute"))
    return days
