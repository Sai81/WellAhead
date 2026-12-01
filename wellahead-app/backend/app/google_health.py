from datetime import date

from .contracts import DateRange
from .normalization import normalize_sleep, normalize_steps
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


def get_main_sleep(client: GoogleClient, window: DateRange) -> dict[str, int | None]:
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

    daily = {}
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
        daily[day] = parsed["value"] if parsed["status"] == "observed" else None
    return daily
