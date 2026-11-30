from datetime import date, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Availability(StrictModel):
    date: date
    start: time
    end: time

    @model_validator(mode="after")
    def valid_interval(self):
        if self.end <= self.start or self.start.tzinfo or self.end.tzinfo:
            raise ValueError("Choose an increasing same-day local interval")
        return self


class UserSettings(StrictModel):
    adult_confirmed: bool = False
    safety: Literal["none", "present", "unsure"] = "unsure"
    willing: bool = False
    duration_minutes: Literal[5, 10] = 5
    timezone: str = "UTC"
    availability: list[Availability] = Field(default_factory=list, max_length=3)
    model_consent: bool = False

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Use an IANA timezone such as Europe/Amsterdam") from None
        return value

    @field_validator("availability")
    @classmethod
    def unique_dates(cls, value):
        if len({slot.date for slot in value}) != len(value):
            raise ValueError("Supply at most one interval per date")
        return value


class DemoSession(StrictModel):
    profile: Literal["usual", "less"] = "usual"
    adult_confirmed: Literal[True]


class Answer(StrictModel):
    question_id: Literal["wear_context", "practical_barrier"]
    answer: str
    expected_revision: int


class Revision(StrictModel):
    expected_revision: int


class Draft(Revision):
    candidate_id: str


class Checkin(StrictModel):
    completion: Literal["done", "partial", "skipped", "unknown"]
    feasibility: int | None = Field(default=None, ge=1, le=5)
    barrier: Literal["none", "busy", "timing", "uncomfortable", "other", "unsure"] | None = None


class SyncRequest(StrictModel):
    full: bool = False


class DeleteData(StrictModel):
    confirmation: Literal["DELETE"]
