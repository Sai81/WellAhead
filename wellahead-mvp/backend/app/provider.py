"""Normalized provider boundary. Errors contain codes, never provider payloads."""

from datetime import date
from typing import Protocol

SOURCE_FAMILY = "users/me/dataSourceFamilies/google-wearables"
ACTIVITY_SCOPE = "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly"
SLEEP_SCOPE = "https://www.googleapis.com/auth/googlehealth.sleep.readonly"
SCOPES = ("openid", ACTIVITY_SCOPE, SLEEP_SCOPE)


class ProviderError(Exception):
    def __init__(self, code: str, message: str = "Provider request failed."):
        self.code = code
        self.message = message
        super().__init__(message)


class HealthProvider(Protocol):
    async def verify_identity(self, connection=None) -> dict: ...

    async def get_daily_steps(self, connection, start: date, end: date) -> list[dict]: ...

    async def get_sleep_sessions(self, connection, start: date, end: date) -> list[dict]: ...


class FixtureProvider:
    """Only explicit demo/test construction can select this adapter."""

    def __init__(self, steps: list[dict], sleep: list[dict]):
        self.steps, self.sleep = steps, sleep

    async def verify_identity(self, connection=None) -> dict:
        return {"status": "connected", "capabilities": ["steps", "sleep"], "identity": "synthetic"}

    async def get_daily_steps(self, connection, start: date, end: date) -> list[dict]:
        return [dict(r) for r in self.steps if start.isoformat() <= r["date"] < end.isoformat()]

    async def get_sleep_sessions(self, connection, start: date, end: date) -> list[dict]:
        return [
            dict(r) for r in self.sleep if start.isoformat() <= r["wake_date"] < end.isoformat()
        ]
