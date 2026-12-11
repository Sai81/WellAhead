import time
from collections.abc import Callable, Iterator

import httpx

SOURCE_FAMILY = "users/me/dataSourceFamilies/google-wearables"
ACTIVITY_SCOPE = "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly"
SLEEP_SCOPE = "https://www.googleapis.com/auth/googlehealth.sleep.readonly"
# Resting heart rate. Optional: everything else works when the student leaves it unticked.
HEART_RATE_SCOPE = (
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly"
)
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.freebusy"
SCOPES = ("openid", ACTIVITY_SCOPE, SLEEP_SCOPE, HEART_RATE_SCOPE, CALENDAR_SCOPE)
# The ones Google Health accepts on its own token (it rejects Calendar's).
HEALTH_SCOPES = frozenset({ACTIVITY_SCOPE, SLEEP_SCOPE, HEART_RATE_SCOPE})


class ProviderError(Exception):
    def __init__(self, code: str, message: str = "Google could not complete this request."):
        self.code = code
        self.message = message
        super().__init__(message)


def scopes_of(token: dict) -> set[str]:
    scope = token.get("scope")
    return set(scope.split()) if isinstance(scope, str) else set()


class GoogleClient:
    def __init__(
        self,
        client: httpx.Client,
        token: dict,
        refresh: Callable[[], dict],
    ):
        self.client = client
        self.token = token
        self.refresh = refresh
        self.refreshed = False

    def request(self, method: str, url: str, **kwargs) -> dict:
        retried = False
        while True:
            response = None
            try:
                response = self.client.request(
                    method,
                    url,
                    headers={"Authorization": f"Bearer {self.token['access_token']}"},
                    **kwargs,
                )
            except httpx.TransportError:
                pass
            if response is None or response.status_code in {429, 500, 502, 503, 504}:
                if retried or (response is not None and "Retry-After" in response.headers):
                    raise ProviderError("PROVIDER_UNAVAILABLE", "Try refreshing again later.")
                retried = True
                continue
            if response.status_code == 401:
                if self.refreshed:
                    raise ProviderError("RECONNECT_REQUIRED", "Reconnect your Google account.")
                self.token = self.refresh()
                self.refreshed = True
                continue
            if response.status_code in {400, 403}:
                try:
                    details = response.json().get("error", {}).get("details", [])
                except (ValueError, AttributeError):
                    details = []
                reasons = (
                    [item.get("reason") for item in details if isinstance(item, dict)]
                    if isinstance(details, list)
                    else []
                )
                if "ACCOUNT_NOT_LINKED" in reasons:
                    raise ProviderError("ACCOUNT_NOT_LINKED", "Link your Google Health account.")
                if "SERVICE_DISABLED" in reasons:
                    raise ProviderError("API_NOT_ENABLED", "Enable the API in Google Cloud.")
                if "DISALLOWED_OAUTH_SCOPES" in reasons:
                    raise ProviderError(
                        "DISALLOWED_OAUTH_SCOPES", "Google rejected this token's permissions."
                    )
                if response.status_code == 403:
                    raise ProviderError(
                        "MISSING_SCOPE", "Check the Google permissions for this source."
                    )
            if not response.is_success:
                raise ProviderError("PROVIDER_UNAVAILABLE")
            try:
                payload = response.json()
            except ValueError:
                raise ProviderError("INVALID_PROVIDER_DATA") from None
            if not isinstance(payload, dict):
                raise ProviderError("INVALID_PROVIDER_DATA")
            return payload


def records_from_pages(
    fetch: Callable[[str | None], dict], field: str, *, time_budget: float = 25
) -> Iterator[dict]:
    token = None
    seen = set()
    deadline = time.monotonic() + time_budget
    for _ in range(100):
        if time.monotonic() >= deadline:
            raise ProviderError(
                "PROVIDER_UNAVAILABLE", "The requested range took too long to load."
            )
        page = fetch(token)
        records = page.get(field, [])
        if not isinstance(records, list) or not all(isinstance(item, dict) for item in records):
            raise ProviderError("INVALID_PROVIDER_DATA")
        yield from records
        token = page.get("nextPageToken")
        if token is None or token == "":
            return
        if not isinstance(token, str) or token in seen:
            raise ProviderError("INVALID_PROVIDER_DATA")
        seen.add(token)
    raise ProviderError("INVALID_PROVIDER_DATA")
