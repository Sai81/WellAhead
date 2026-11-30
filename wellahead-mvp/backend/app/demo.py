"""Clearly fictional records, isolated by process mode and database."""

from datetime import timedelta
from uuid import uuid4

from .models import Connection, DailyRecord, Plan, User
from .schemas import UserSettings


def demo_user(db, profile, now):
    user_id = str(uuid4())
    today = now.date()
    settings = UserSettings(
        adult_confirmed=True,
        safety="none",
        willing=True,
        availability=[
            {"date": today + timedelta(days=i), "start": "12:00", "end": "12:30"} for i in (1, 2, 3)
        ],
    ).model_dump(mode="json")
    settings["demo_profile"] = profile
    user = User(id=user_id, settings=settings)
    db.add(user)
    db.flush()
    streams = {
        key: {"status": "success", "last_success": now.isoformat(), "count": 21}
        for key in ("steps", "sleep")
    }
    db.add(Connection(user_id=user_id, status="connected", streams=streams))
    for i in range(21, 0, -1):
        day = (today - timedelta(days=i)).isoformat()
        value = (8000 if i > 7 else 4000) + (i % 3 - 1) * 200
        for metric, amount in (("recorded_steps", value), ("main_sleep_minutes", 420 + i % 4 * 10)):
            record_id = str(uuid4())
            db.add(
                DailyRecord(
                    id=record_id,
                    user_id=user_id,
                    metric=metric,
                    civil_date=day,
                    source_family="synthetic",
                    payload={
                        "date": day,
                        "metric": metric,
                        "value": amount,
                        "status": "observed",
                        "wear_coverage": "unknown",
                        "provisional": False,
                        "source": "synthetic",
                        "evidence_id": f"daily:{record_id}:1",
                        "retrieved_at": now.isoformat(),
                    },
                )
            )
    return user


def past_plan(db, user_id, now):
    items = []
    for i in (3, 2, 1):
        start = (now - timedelta(days=i)).replace(hour=12, minute=0, second=0, microsecond=0)
        end = start + timedelta(minutes=5)
        items.append(
            {
                "id": f"past-day-{i}",
                "date": start.date().isoformat(),
                "start": "12:00",
                "end": "12:05",
                "starts_at": start.isoformat(),
                "ends_at": end.isoformat(),
                "timezone": "UTC",
                "completion": "unknown",
                "feasibility": None,
                "barrier": None,
            }
        )
    plan = Plan(
        id=str(uuid4()),
        user_id=user_id,
        state="active",
        payload={
            "title": "Fictional past easy-walk plan",
            "items": items,
            "duration_minutes": 5,
            "synthetic": True,
            "approved_at": (now - timedelta(days=4)).isoformat(),
            "notice": "Seeded fictional history for demonstrating a persisted check-in.",
        },
    )
    db.add(plan)
    return plan
