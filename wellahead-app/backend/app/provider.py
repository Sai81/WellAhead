import time
from collections.abc import Callable, Iterator

import httpx

SOURCE_FAMILY = "users/me/dataSourceFamilies/google-wearables"
ACTIVITY_SCOPE = "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly"
SLEEP_SCOPE = "https://www.googleapis.com/auth/googlehealth.sleep.readonly"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.freebusy"
SCOPES = ("openid", ACTIVITY_SCOPE, SLEEP_SCOPE, CALENDAR_SCOPE)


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
            if response.status_code == 403:
                raise ProviderError(
                    "MISSING_SCOPE", "Check the Google permissions for this source."
                )
            if response.status_code == 400:
                try:
                    details = response.json().get("error", {}).get("details", [])
                except (ValueError, AttributeError):
                    details = []
                if isinstance(details, list) and any(
                    isinstance(item, dict) and item.get("reason") == "ACCOUNT_NOT_LINKED"
                    for item in details
                ):
                    raise ProviderError("ACCOUNT_NOT_LINKED", "Link your Google Health account.")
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
