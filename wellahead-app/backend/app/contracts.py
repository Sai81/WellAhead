from datetime import date
from typing import Literal, NotRequired, TypedDict
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Every routine WellAhead tracks. All eight are compared against a baseline, can be flagged in
# the check-in, anticipated in the look ahead, and given a goal on the dashboard.
Metric = Literal[
    "steps", "sleep", "bedtime", "wake_time",
    "active_zone_minutes", "resting_hr", "workout_minutes", "calories_out",
]
Mode = Literal["demo", "live"]
Unit = Literal["steps", "minutes", "clock_minutes", "bpm", "kcal"]
HealthStatus = Literal["ready", "not_fetched", "unavailable", "partial"]
UNITS: dict[Metric, Unit] = {
    "steps": "steps",
    "sleep": "minutes",
    # Minutes after midnight of the evening before the wake date, so later always means larger:
    # 11:30 PM is 1410, 1:10 AM is 1510.
    "bedtime": "clock_minutes",
    # Minutes after midnight of the wake date itself.
    "wake_time": "clock_minutes",
    "active_zone_minutes": "minutes",
    "resting_hr": "bpm",
    "workout_minutes": "minutes",
    "calories_out": "kcal",
}
METRICS: tuple[Metric, ...] = tuple(UNITS)
# The key each metric carries on a HealthDay. Only sleep's differs from its own name.
FIELDS: dict[Metric, str] = {m: ("sleep_minutes" if m == "sleep" else m) for m in METRICS}
LABELS: dict[Metric, str] = {
    "steps": "Daily steps",
    "sleep": "Main sleep",
    "bedtime": "Fell asleep at",
    "wake_time": "Woke up",
    "active_zone_minutes": "Active Zone Minutes",
    "resting_hr": "Resting heart rate",
    "workout_minutes": "Workout",
    "calories_out": "Calories burnt",
}
# Which metrics a real Google account can supply. The rest are demo-only: resting heart rate
# needs a permission this app doesn't ask for, and neither workout minutes nor calories has a
# reader in google_health.py. They still behave as full routines, but on a live account they
# report "not fetched" rather than inventing a number.
LIVE_METRICS: frozenset[Metric] = frozenset(
    {"steps", "sleep", "bedtime", "wake_time", "active_zone_minutes"}
)

# Context measures were the earlier, read-only treatment of the four extra Fitbit readings.
# They are full routines now, so nothing is computed down this path; the type stays because the
# check-in payload still carries the (empty) list.
ContextMetric = Literal["bedtime", "wake_time", "active_zone_minutes", "resting_hr"]
CONTEXT_METRICS: tuple[ContextMetric, ...] = ()
CONTEXT_UNITS: dict[ContextMetric, str] = {
    "bedtime": "clock_minutes",
    "wake_time": "clock_minutes",
    "active_zone_minutes": "minutes",
    "resting_hr": "bpm",
}


class HealthDay(TypedDict):
    date: str
    steps: int | None
    sleep_minutes: int | None
    bedtime: NotRequired[int | None]
    wake_time: NotRequired[int | None]
    active_zone_minutes: NotRequired[int | None]
    resting_hr: NotRequired[int | None]
    workout_minutes: NotRequired[int | None]
    calories_out: NotRequired[int | None]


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
    # Present when the source has any context measures; a measure it lacks is simply absent.
    context_streams: NotRequired[dict[ContextMetric, HealthStream]]


# The categories the dashboard groups booked time into. Google's freeBusy endpoint returns no
# such thing, so `category` is only ever present on demo data; live blocks arrive without it and
# the chart falls back to a single "Booked" series. Adding it for real would mean reading event
# details, which is a wider OAuth scope than this app asks for.
BusyCategory = Literal["classes", "study", "exams", "work", "exercise", "life"]


class BusyInterval(TypedDict):
    start: str
    end: str
    category: NotRequired[BusyCategory]
    # Titles and WellAhead event markers are demo-only. Google freeBusy returns times.
    title: NotRequired[str]
    source: NotRequired[Literal["wellahead"]]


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
    reference_days: int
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
    # At least 1: the journeys divide by the goal, so 0 would make every change undefined.
    value: int = Field(strict=True, ge=1, le=100_000)
