"""Read-only Google Health v4 adapter; authoritative responses are staged in memory."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime

import httpx

from .normalization import invalid, normalize_sleep, normalize_steps
from .provider import ACTIVITY_SCOPE, SLEEP_SCOPE, SOURCE_FAMILY, ProviderError

BASE = "https://health.googleapis.com/v4/users/me"


class GoogleHealthProvider:
    def __init__(
        self,
        token: dict,
        *,
        client: httpx.AsyncClient | None = None,
        refresh: Callable[[], Awaitable[dict]] | None = None,
        sleep=asyncio.sleep,
    ):
        self.token = dict(token)
        self.client = client
        self.refresh = refresh
        self.sleep = sleep

    @property
    def scopes(self) -> set[str]:
        scope = self.token.get("scope", "")
        return set(scope.split() if isinstance(scope, str) else scope)

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        if self.client is None:
            async with httpx.AsyncClient(timeout=15.0) as client:
                return await self._with_client(client, method, path, **kwargs)
        return await self._with_client(self.client, method, path, **kwargs)

    async def _with_client(self, client, method, path, **kwargs):
        refreshed = False
        retries = 0
        while True:
            try:
                response = await client.request(
                    method,
                    BASE + path,
                    headers={
                        "Authorization": "Bearer " + self.token.get("access_token", ""),
                        "Accept": "application/json",
                    },
                    timeout=15.0,
                    **kwargs,
                )
            except httpx.TransportError:
                if retries >= 3:
                    raise ProviderError(
                        "PROVIDER_UNAVAILABLE", "Google Health is temporarily unavailable."
                    ) from None
                await self.sleep(2**retries)
                retries += 1
                continue
            if response.status_code == 401:
                if self.refresh is not None and not refreshed:
                    refreshed = True
                    self.token = {**self.token, **(await self.refresh())}
                    continue
                raise ProviderError("RECONNECT_REQUIRED", "Reconnect your Google account.")
            if response.status_code in {429, 500, 502, 503, 504}:
                if retries >= 3:
                    raise ProviderError(
                        "PROVIDER_UNAVAILABLE", "Google Health is temporarily unavailable."
                    )
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else 2**retries
                except ValueError:
                    try:
                        delay = (
                            parsedate_to_datetime(retry_after) - datetime.now(UTC)
                        ).total_seconds()
                    except (ValueError, TypeError):
                        delay = 2**retries
                # Do not hammer the provider or hold the local worker indefinitely.
                if delay > 30:
                    raise ProviderError(
                        "PROVIDER_UNAVAILABLE",
                        "Google Health requested a later retry. Try again later.",
                    )
                await self.sleep(max(0, delay))
                retries += 1
                continue
            try:
                payload = response.json()
            except ValueError:
                raise invalid() from None
            if not isinstance(payload, dict):
                raise invalid()
            if response.status_code == 400:
                error = payload.get("error", {})
                if not isinstance(error, dict):
                    raise invalid()
                details = error.get("details", [])
                if not isinstance(details, list):
                    raise invalid()
                if any(
                    isinstance(d, dict) and d.get("reason") == "ACCOUNT_NOT_LINKED" for d in details
                ):
                    raise ProviderError(
                        "ACCOUNT_NOT_LINKED",
                        "Open the Google Health app, link this Google account, then reconnect.",
                    )
            if response.status_code == 403:
                raise ProviderError(
                    "MISSING_SCOPE", "Grant the read-only health permissions, then reconnect."
                )
            if response.is_error:
                raise ProviderError("PROVIDER_UNAVAILABLE", "Google Health rejected the request.")
            return payload

    async def verify_identity(self, connection=None) -> dict:
        capabilities = [
            name
            for name, scope in (("steps", ACTIVITY_SCOPE), ("sleep", SLEEP_SCOPE))
            if scope in self.scopes
        ]
        if not capabilities:
            return {"status": "partial_permissions", "capabilities": [], "identity": None}
        try:
            identity = await self._request("GET", "/identity")
        except ProviderError as exc:
            if exc.code == "ACCOUNT_NOT_LINKED":
                return {"status": "account_not_linked", "capabilities": [], "identity": None}
            raise
        if not isinstance(identity.get("healthUserId"), str) or not identity["healthUserId"]:
            raise invalid()
        return {
            "status": "connected" if len(capabilities) == 2 else "partial_permissions",
            "capabilities": capabilities,
            "identity": identity["healthUserId"],
        }

    async def get_daily_steps(self, connection, start: date, end: date) -> list[dict]:
        if ACTIVITY_SCOPE not in self.scopes:
            raise ProviderError("MISSING_SCOPE", "Activity permission is missing.")
        if not start < end or (end - start).days > 90:
            raise ValueError("Steps range must contain 1–90 civil days.")

        def civil(day):
            return {"date": {"year": day.year, "month": day.month, "day": day.day}, "time": {}}

        body = {
            "range": {"start": civil(start), "end": civil(end)},
            "windowSizeDays": 1,
            "dataSourceFamily": SOURCE_FAMILY,
        }
        points = []
        seen = set()
        for _ in range(100):
            result = await self._request(
                "POST", "/dataTypes/steps/dataPoints:dailyRollUp", json=body
            )
            batch = result.get("rollupDataPoints", [])
            if not isinstance(batch, list) or not all(isinstance(p, dict) for p in batch):
                raise invalid()
            points.extend(batch)
            token = result.get("nextPageToken")
            if not token:
                return normalize_steps(points, start, end)
            if not isinstance(token, str) or token in seen:
                raise invalid()
            seen.add(token)
            body = {**body, "pageToken": token}
        raise invalid()

    async def get_sleep_sessions(self, connection, start: date, end: date) -> list[dict]:
        if SLEEP_SCOPE not in self.scopes:
            raise ProviderError("MISSING_SCOPE", "Sleep permission is missing.")
        if not start < end:
            raise ValueError("Sleep range must be nonempty.")
        params = {
            "filter": f'sleep.interval.civil_end_time >= "{start.isoformat()}" AND sleep.interval.civil_end_time < "{end.isoformat()}"',
            "pageSize": 25,
            "dataSourceFamily": SOURCE_FAMILY,
        }
        records, seen = [], set()
        for _ in range(100):
            result = await self._request(
                "GET", "/dataTypes/sleep/dataPoints:reconcile", params=params
            )
            points = result.get("dataPoints", [])
            if not isinstance(points, list):
                raise invalid()
            records.extend(normalize_sleep(p) for p in points)
            token = result.get("nextPageToken")
            if not token:
                if any(not start.isoformat() <= r["wake_date"] < end.isoformat() for r in records):
                    raise invalid()
                return records
            if not isinstance(token, str) or token in seen:
                raise invalid()
            seen.add(token)
            params = {**params, "pageToken": token}
        raise invalid()
