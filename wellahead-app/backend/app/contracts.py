from datetime import date
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

Metric = Literal["steps", "sleep"]
Mode = Literal["demo", "live"]
MINUTES_ASLEEP = "minutes"
UNITS = {"steps": "steps", "sleep": MINUTES_ASLEEP}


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
