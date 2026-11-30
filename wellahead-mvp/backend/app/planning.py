"""Small, explicit scheduling rules. This module never activates a plan."""

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ACTION_VERSION = "easy-walk-v1"
GUIDANCE_ID = "cdc-manageable-activity-v1"


def confirmed_wear(comparison: dict, context: dict, answers: dict) -> str | None:
    return answers.get("wear_context", context.get("wear_context")) or (
        "usual_wear" if comparison.get("recent_wear_confirmed") else None
    )


def barrier(context: dict, answers: dict) -> str | None:
    return answers.get("practical_barrier", context.get("practical_barrier"))


def _unambiguous_local(day: date, clock: time, zone: ZoneInfo) -> datetime | None:
    """Reject nonexistent and repeated local times instead of guessing a DST fold."""
    naive = datetime.combine(day, clock)
    first, second = naive.replace(tzinfo=zone, fold=0), naive.replace(tzinfo=zone, fold=1)
    if first.utcoffset() != second.utcoffset():
        return None
    if first.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != naive:
        return None
    return first


def build_candidate(
    comparison: dict,
    context: dict,
    answers: dict,
    revision: int = 1,
    content_approved: bool = False,
) -> dict | None:
    """Return the sole user-selected duration candidate or None if ineligible."""
    if not content_approved or comparison.get("status") != "decrease":
        return None
    if (
        context.get("adult_confirmed") is not True
        or context.get("safety") != "none"
        or context.get("willing") is not True
    ):
        return None
    if confirmed_wear(comparison, context, answers) != "usual_wear":
        return None
    duration = context.get("duration_minutes", 5)
    if isinstance(duration, bool) or duration not in (5, 10):
        return None
    try:
        today = date.fromisoformat(context.get("today", comparison["today"]))
        zone = ZoneInfo(context.get("timezone", "UTC"))
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError):
        return None
    availability = context.get("availability", [])
    if not isinstance(availability, list):
        return None
    slots = {}
    for slot in availability:
        if not isinstance(slot, dict) or slot.get("date") in slots:
            return None
        slots[slot.get("date")] = slot
    items = []
    for offset in (1, 2, 3):
        day = today + timedelta(days=offset)
        slot = slots.get(day.isoformat())
        if not slot:
            return None
        try:
            start_clock, end_clock = (
                time.fromisoformat(slot["start"]),
                time.fromisoformat(slot["end"]),
            )
            if start_clock.tzinfo or end_clock.tzinfo:
                return None
            start = _unambiguous_local(day, start_clock, zone)
            available_end = _unambiguous_local(day, end_clock, zone)
        except (KeyError, TypeError, ValueError):
            return None
        if start is None or available_end is None or start >= available_end:
            return None
        end = start + timedelta(minutes=duration)
        if end > available_end:
            return None
        if _unambiguous_local(day, end.time(), zone) is None:
            return None
        if end.astimezone(UTC) - start.astimezone(UTC) != timedelta(minutes=duration):
            return None
        if barrier(context, answers) == "evenings_impractical" and end.time() > time(18):
            return None
        items.append(
            {
                "id": f"day-{offset}",
                "date": day.isoformat(),
                "start": start.strftime("%H:%M"),
                "end": end.strftime("%H:%M"),
                "starts_at": start.astimezone(UTC).isoformat(),
                "ends_at": end.astimezone(UTC).isoformat(),
                "timezone": str(zone),
                "completion": "unknown",
                "feasibility": None,
                "barrier": None,
            }
        )
    binding = {
        "comparison": comparison.get("id"),
        "items": items,
        "duration": duration,
        "revision": revision,
        "action_version": ACTION_VERSION,
        "context": {
            key: context[key]
            for key in (
                "adult_confirmed",
                "safety",
                "willing",
                "duration_minutes",
                "timezone",
                "today",
                "availability",
                "wear_context",
                "practical_barrier",
            )
            if key in context
        },
        "answers": answers,
    }
    digest = hashlib.sha256(json.dumps(binding, sort_keys=True, default=str).encode()).hexdigest()[
        :24
    ]
    return {
        "id": f"candidate:{digest}",
        "action_id": f"easy_walk_{duration}m",
        "action_version": ACTION_VERSION,
        "duration_minutes": duration,
        "revision": revision,
        "title": f"A {duration}-minute easy walk",
        "description": "Try one manageable movement habit for the next three days, then review whether it was practical.",
        "items": items,
        "guidance_ids": [GUIDANCE_ID],
        "assumptions": ["For this prototype, evening starts at 18:00 local time."]
        if barrier(context, answers) == "evenings_impractical"
        else [],
    }


def summarize_checkins(items: list[dict]) -> dict:
    """Report completion separately from feasibility, preserving unknown responses."""
    counts = {
        key: sum(item.get("completion", "unknown") == key for item in items)
        for key in ("done", "partial", "skipped", "unknown")
    }
    ratings = [item["feasibility"] for item in items if item.get("feasibility") is not None]
    return {
        "completion": counts,
        "total": len(items),
        "feasibility_responses": len(ratings),
        "mean_feasibility": sum(ratings) / len(ratings) if ratings else None,
    }
