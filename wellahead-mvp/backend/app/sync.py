"""Single-process refresh with complete-window publication and deletion fencing."""

import asyncio
import hashlib
import logging
from datetime import date, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError

from .google_health import GoogleHealthProvider
from .models import Connection, DailyRecord, SleepSession, SyncAttempt, User
from .oauth import OAuthService, TokenVault
from .provider import ProviderError
from .services import fail


def _publish_steps(db, user_id, start, end, values, now):
    existing = {
        (r.civil_date, r.source_family): r
        for r in db.scalars(
            select(DailyRecord).where(
                DailyRecord.user_id == user_id,
                DailyRecord.metric == "recorded_steps",
                DailyRecord.civil_date >= start.isoformat(),
                DailyRecord.civil_date < end.isoformat(),
            )
        )
    }
    keep = set()
    for item in values:
        day = date.fromisoformat(item["date"])
        if not start <= day < end:
            raise ProviderError("INVALID_PROVIDER_DATA", "Record outside requested window")
        source = item.get("source_family", "users/me/dataSourceFamilies/google-wearables")
        key = (day.isoformat(), source)
        if key in keep:
            raise ProviderError("INVALID_PROVIDER_DATA", "Duplicate daily value")
        keep.add(key)
        row = existing.get(key)
        if row:
            row.revision += 1
        else:
            row = DailyRecord(
                id=str(uuid4()),
                user_id=user_id,
                metric="recorded_steps",
                civil_date=day.isoformat(),
                source_family=source,
                revision=1,
            )
            db.add(row)
        row.payload = {
            **item,
            "metric": "recorded_steps",
            "retrieved_at": now.isoformat(),
            "evidence_id": f"daily:{row.id}:{row.revision}",
        }
    for key, row in existing.items():
        if key not in keep:
            db.delete(row)


def _publish_sleep(db, user_id, start, end, values, now):
    # Complete authoritative wake-date window replaces moved/deleted sessions.
    db.execute(
        delete(SleepSession).where(
            SleepSession.user_id == user_id,
            SleepSession.wake_date >= start.isoformat(),
            SleepSession.wake_date < end.isoformat(),
        )
    )
    db.execute(
        delete(DailyRecord).where(
            DailyRecord.user_id == user_id,
            DailyRecord.metric == "main_sleep_minutes",
            DailyRecord.civil_date >= start.isoformat(),
            DailyRecord.civil_date < end.isoformat(),
        )
    )
    daily = {}
    seen = set()
    for item in values:
        day = item["wake_date"]
        if not start <= date.fromisoformat(day) < end:
            continue  # Provider end-time query can include an offset-boundary session.
        provider_key = (
            item.get("provider_key")
            or "interval:"
            + hashlib.sha256(
                (str(item.get("start_time")) + "|" + str(item.get("end_time"))).encode()
            ).hexdigest()
        )
        if provider_key in seen:
            raise ProviderError("INVALID_PROVIDER_DATA", "Duplicate reconciled sleep session")
        seen.add(provider_key)
        db.add(
            SleepSession(
                id=str(uuid4()),
                user_id=user_id,
                wake_date=day,
                provider_key=provider_key,
                payload=item,
            )
        )
        if item.get("main_sleep"):
            daily.setdefault(day, []).append(item)
    for day, sessions in daily.items():
        if len(sessions) != 1:
            raise ProviderError("INVALID_PROVIDER_DATA", "Multiple main sleeps on one wake date")
        amounts = [s.get("minutes_asleep") for s in sessions]
        value = sum(amounts) if all(v is not None for v in amounts) else None
        status = sessions[0].get("status", "observed" if value is not None else "missing")
        if status != "observed":
            value = None
        ident = str(uuid4())
        db.add(
            DailyRecord(
                id=ident,
                user_id=user_id,
                metric="main_sleep_minutes",
                civil_date=day,
                source_family="users/me/dataSourceFamilies/google-wearables",
                payload={
                    "date": day,
                    "value": value,
                    "status": status,
                    "retrieved_at": now.isoformat(),
                    "evidence_id": f"daily:{ident}:1",
                },
            )
        )


async def sync_user(app, user_id, *, full=False):
    lock = app.state.sync_locks.setdefault(user_id, asyncio.Lock())
    if lock.locked():
        fail(409, "SYNC_BUSY")
    async with lock:
        with app.state.db() as db:
            user, connection = db.get(User, user_id), db.get(Connection, user_id)
            if (
                not user
                or not connection
                or connection.status not in {"connected", "partial_permissions"}
            ):
                fail(409, "RECONNECT_REQUIRED")
            generation = connection.generation
            today = app.state.now().astimezone(ZoneInfo(user.settings["timezone"])).date()
            start, end = today - timedelta(days=21 if full else 7), today + timedelta(days=1)
            if app.state.settings.app_mode != "live" and app.state.provider_factory is None:
                # Fictional fixtures do not become fresh merely by pressing refresh.
                return {
                    "streams": connection.streams,
                    "notice": "Synthetic fixture snapshot; no live retrieval was performed.",
                }
            factory = app.state.provider_factory
            if factory:
                provider = factory(user, connection)
            else:
                settings = app.state.settings
                try:
                    vault = TokenVault(settings.token_encryption_key)
                    token = vault.decrypt(connection.encrypted_token)
                except (ProviderError, ValueError, TypeError, AttributeError):
                    connection.status = "reconnect_required"
                    db.commit()
                    fail(
                        409,
                        "RECONNECT_REQUIRED",
                        "Restore the original local encryption key or reconnect. Existing records are preserved.",
                    )

                async def refresh():
                    with app.state.db() as fresh:
                        current = fresh.get(Connection, user_id)
                        if not current or current.generation != generation:
                            raise ProviderError("RECONNECT_REQUIRED", "Connection changed")
                        old_token = vault.decrypt(current.encrypted_token)
                    oauth = OAuthService(
                        settings.google_client_id,
                        settings.google_client_secret,
                        settings.google_redirect_uri,
                    )
                    new_token = await oauth.refresh(old_token)
                    with app.state.db() as fresh:
                        current = fresh.get(Connection, user_id)
                        if not current or current.generation != generation:
                            raise ProviderError("RECONNECT_REQUIRED", "Connection changed")
                        current.encrypted_token = vault.encrypt(new_token)
                        fresh.commit()
                    return new_token

                provider = GoogleHealthProvider(token, refresh=refresh)
        results = {}
        try:
            for stream, fetch, publish in (
                ("steps", provider.get_daily_steps, _publish_steps),
                ("sleep", provider.get_sleep_sessions, _publish_sleep),
            ):
                attempt_id = str(uuid4())
                with app.state.db() as db:
                    current = db.get(Connection, user_id)
                    if (
                        not current
                        or current.generation != generation
                        or current.status == "disconnected"
                    ):
                        return {"streams": results, "interrupted": True}
                    db.add(
                        SyncAttempt(
                            id=attempt_id,
                            user_id=user_id,
                            stream=stream,
                            start=start.isoformat(),
                            end=end.isoformat(),
                            state="running",
                        )
                    )
                    db.commit()
                try:
                    values = await fetch(None, start, end)
                    if stream == "steps":
                        values = [
                            {
                                **item,
                                "provisional": item.get("provisional", False)
                                or item["date"] == today.isoformat(),
                            }
                            for item in values
                        ]
                    now = app.state.now()
                    with app.state.db() as db:
                        current = db.get(Connection, user_id)
                        if (
                            not current
                            or current.generation != generation
                            or current.status == "disconnected"
                        ):
                            return {"streams": results, "interrupted": True}
                        publish(db, user_id, start, end, values, now)
                        result = {
                            "status": "success",
                            "last_success": now.isoformat(),
                            "count": len(values),
                        }
                        current.streams = {**current.streams, stream: result}
                        attempt = db.get(SyncAttempt, attempt_id)
                        attempt.state, attempt.count = "success", len(values)
                        db.commit()
                        results[stream] = result
                except (ProviderError, ValueError, KeyError, TypeError) as error:
                    code = (
                        error.code if isinstance(error, ProviderError) else "INVALID_PROVIDER_DATA"
                    )
                    with app.state.db() as db:
                        current = db.get(Connection, user_id)
                        if not current or current.generation != generation:
                            return {"streams": results, "interrupted": True}
                        old = current.streams.get(stream, {})
                        result = {**old, "status": "error", "error": code}
                        current.streams = {**current.streams, stream: result}
                        if code == "RECONNECT_REQUIRED":
                            current.status = "reconnect_required"
                        attempt = db.get(SyncAttempt, attempt_id)
                        attempt.state, attempt.error = "failed", code
                        db.commit()
                        results[stream] = result
        finally:
            close = getattr(provider, "aclose", None)
            if close:
                await close()
        return {"streams": results}


async def periodic_sync(app):
    while True:
        await asyncio.sleep(app.state.settings.sync_interval_seconds)
        with app.state.db() as db:
            users = list(
                db.scalars(
                    select(Connection.user_id).where(
                        Connection.status.in_(["connected", "partial_permissions"])
                    )
                )
            )
        for user_id in users:
            try:
                await sync_user(app, user_id)
            except (HTTPException, ProviderError, SQLAlchemyError, ValueError):
                # Deliberately omit payloads, credential-bearing exceptions and health data.
                logging.getLogger(__name__).warning(
                    "Periodic sync did not complete; inspect sanitized connection status."
                )
