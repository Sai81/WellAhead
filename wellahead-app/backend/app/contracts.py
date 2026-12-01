from datetime import date
from typing import Literal, TypedDict
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

Metric = Literal["steps", "sleep"]
Mode = Literal["demo", "live"]
Unit = Literal["steps", "minutes"]
HealthStatus = Literal["ready", "not_fetched", "unavailable", "partial"]
UNITS: dict[Metric, Unit] = {"steps": "steps", "sleep": "minutes"}


class HealthDay(TypedDict):
    date: str
    steps: int | None
    sleep_minutes: int | None


class HealthStream(TypedDict):
    status: HealthStatus
    usable_days: int
    last_success_at: str | None
    error_code: str | None


class DatedEvidence(TypedDict):
    mode: Mode
    start_date: str
    end_date: str


class HealthDays(DatedEvidence):
    units: dict[Metric, Unit]
    days: list[HealthDay]
    streams: dict[Metric, HealthStream]


class BusyInterval(TypedDict):
    start: str
    end: str


class CalendarBusy(DatedEvidence):
    timezone: str
    status: Literal["ready", "unavailable"]
    busy: list[BusyInterval] | None
    fetched_at: str | None
    error_code: str | None


class RoutineMetric(TypedDict):
    metric: Metric
    unit: Unit
    usual: int | float | None
    goal: int | None
    usable_days: int
    required_days: int
    source_status: HealthStatus
    last_success_at: str | None


class ReferenceSettings(DatedEvidence):
    metrics: list[RoutineMetric]


class DateRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def bounded(self):
        if not 1 <= (self.end_date - self.start_date).days <= 90:
            raise ValueError("Choose a date range of 1–90 days.")
        return self


class CalendarRange(DateRange):
    timezone: str

    @model_validator(mode="after")
    def valid_timezone(self):
        try:
            ZoneInfo(self.timezone)
        except (KeyError, ValueError):
            raise ValueError("Use a valid IANA timezone.") from None
        return self


class GoalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = Field(strict=True, ge=0, le=100_000)
