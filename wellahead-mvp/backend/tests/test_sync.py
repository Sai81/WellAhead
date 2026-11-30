"""Authoritative publication and connection fencing, entirely without external calls."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import select

from app import sync
from app.config import Settings
from app.db import make_database
from app.models import Base, Connection, DailyRecord, SleepSession, SyncAttempt, User
from app.oauth import TokenVault
from app.provider import SOURCE_FAMILY, ProviderError

NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)
OLDER = NOW - timedelta(hours=2)


def step(day="2026-10-31", value=4000):
    return {
        "date": day,
        "value": value,
        "status": "observed",
        "wear_coverage": "unknown",
        "provisional": False,
        "source_family": SOURCE_FAMILY,
    }


def sleep(key="fictional-sleep", day="2026-10-31", value=420):
    return {
        "provider_key": key,
        "wake_date": day,
        "main_sleep": True,
        "minutes_asleep": value,
        "status": "observed",
    }


class MutableProvider:
    def __init__(self):
        self.steps = [step("2026-10-30", 8000), step()]
        self.sleep = [sleep()]
        self.errors = {}
        self.started, self.release = asyncio.Event(), asyncio.Event()
        self.block = None
        self.closed = False

    async def _fetch(self, stream):
        if self.block == stream:
            self.started.set()
            await self.release.wait()
        if stream in self.errors:
            raise self.errors[stream]
        return [dict(item) for item in getattr(self, stream)]

    async def get_daily_steps(self, connection, start, end):
        return await self._fetch("steps")

    async def get_sleep_sessions(self, connection, start, end):
        return await self._fetch("sleep")

    async def aclose(self):
        self.closed = True


@pytest.fixture
def setup_sync(tmp_path):
    settings = Settings(
        app_mode="test", database_url=f"sqlite:///{tmp_path / 'test.db'}", _env_file=None
    )
    engine, db_factory = make_database(settings.database_url)
    Base.metadata.create_all(engine)
    provider = MutableProvider()
    app = SimpleNamespace(
        state=SimpleNamespace(
            settings=settings,
            db=db_factory,
            engine=engine,
            sync_locks={},
            now=lambda: NOW,
            provider_factory=lambda user, connection: provider,
        )
    )
    with db_factory() as db:
        db.add(
            User(id="owner", subject="fictional-subject", settings={"timezone": "Europe/Amsterdam"})
        )
        db.flush()
        db.add(Connection(user_id="owner", status="connected", generation=1, streams={}))
        db.commit()
    yield app, provider
    engine.dispose()


def stored_steps(app):
    with app.state.db() as db:
        return {
            row.civil_date: row.payload
            for row in db.scalars(
                select(DailyRecord).where(
                    DailyRecord.user_id == "owner", DailyRecord.metric == "recorded_steps"
                )
            )
        }


async def test_repeated_refresh_replaces_corrected_and_removed_records(setup_sync):
    app, provider = setup_sync
    await sync.sync_user(app, "owner")
    initial = stored_steps(app)
    await sync.sync_user(app, "owner")
    assert len(stored_steps(app)) == 2
    provider.steps = [step(value=0)]
    result = await sync.sync_user(app, "owner")
    actual = stored_steps(app)
    assert list(actual) == ["2026-10-31"]
    assert actual["2026-10-31"]["value"] == 0
    assert actual["2026-10-31"]["evidence_id"] != initial["2026-10-31"]["evidence_id"]
    assert result["streams"]["steps"]["count"] == 1
    assert provider.closed


async def test_empty_success_clears_authoritative_window_only(setup_sync):
    app, provider = setup_sync
    with app.state.db() as db:
        db.add(
            DailyRecord(
                id="outside",
                user_id="owner",
                metric="recorded_steps",
                civil_date="2026-09-01",
                source_family=SOURCE_FAMILY,
                payload=step("2026-09-01", 1234),
            )
        )
        db.commit()
    await sync.sync_user(app, "owner")
    provider.steps, provider.sleep = [], []
    await sync.sync_user(app, "owner")
    assert list(stored_steps(app)) == ["2026-09-01"]
    with app.state.db() as db:
        assert not list(db.scalars(select(SleepSession)))
        assert not list(
            db.scalars(select(DailyRecord).where(DailyRecord.metric == "main_sleep_minutes"))
        )


async def test_sleep_corrections_replace_old_wake_date_and_removed_sessions(setup_sync):
    app, provider = setup_sync
    await sync.sync_user(app, "owner")
    provider.sleep = [sleep(day="2026-10-30", value=390)]
    await sync.sync_user(app, "owner")
    with app.state.db() as db:
        rows = list(db.scalars(select(SleepSession)))
        assert len(rows) == 1 and rows[0].wake_date == "2026-10-30"
        summaries = list(
            db.scalars(select(DailyRecord).where(DailyRecord.metric == "main_sleep_minutes"))
        )
        assert len(summaries) == 1 and summaries[0].payload["value"] == 390


async def test_pending_sleep_minutes_are_not_published_as_observed(setup_sync):
    app, provider = setup_sync
    provider.sleep = [{**sleep(), "status": "processing"}]
    await sync.sync_user(app, "owner")
    with app.state.db() as db:
        summary = db.scalar(select(DailyRecord).where(DailyRecord.metric == "main_sleep_minutes"))
        assert summary.payload["status"] == "processing"
        assert summary.payload["value"] is None


async def test_multiple_main_sleep_sessions_fail_atomically_instead_of_summing(setup_sync):
    app, provider = setup_sync
    await sync.sync_user(app, "owner")
    provider.sleep = [sleep("first", value=100), sleep("second", value=200)]
    result = await sync.sync_user(app, "owner")
    assert result["streams"]["sleep"]["error"] == "INVALID_PROVIDER_DATA"
    with app.state.db() as db:
        assert len(list(db.scalars(select(SleepSession)))) == 1
        summary = db.scalar(select(DailyRecord).where(DailyRecord.metric == "main_sleep_minutes"))
        assert summary.payload["value"] == 420


async def test_optional_provider_identifier_uses_window_replacement_without_duplicates(setup_sync):
    app, provider = setup_sync
    provider.sleep = [
        {
            **sleep(key=None),
            "start_time": "2026-10-30T22:00:00Z",
            "end_time": "2026-10-31T06:00:00Z",
        }
    ]
    await sync.sync_user(app, "owner")
    await sync.sync_user(app, "owner")
    with app.state.db() as db:
        sessions = list(db.scalars(select(SleepSession)))
        assert len(sessions) == 1
        assert sessions[0].provider_key.startswith("interval:")


async def test_current_civil_day_is_provisional_even_when_provider_omits_flag(setup_sync):
    app, provider = setup_sync
    provider.steps = [step("2026-11-01", 1234)]
    await sync.sync_user(app, "owner")
    assert stored_steps(app)["2026-11-01"]["provisional"] is True


async def test_failed_refresh_preserves_values_and_previous_success_timestamp(setup_sync):
    app, provider = setup_sync
    app.state.now = lambda: OLDER
    await sync.sync_user(app, "owner")
    previous = stored_steps(app)
    app.state.now = lambda: NOW
    provider.errors["steps"] = ProviderError("PROVIDER_UNAVAILABLE", "sanitized failure")
    result = await sync.sync_user(app, "owner")
    assert stored_steps(app) == previous
    assert result["streams"]["steps"] == {
        "status": "error",
        "last_success": OLDER.isoformat(),
        "count": 2,
        "error": "PROVIDER_UNAVAILABLE",
    }
    assert result["streams"]["sleep"]["last_success"] == NOW.isoformat()
    with app.state.db() as db:
        attempts = list(db.scalars(select(SyncAttempt).where(SyncAttempt.stream == "steps")))
        assert sorted(row.state for row in attempts) == ["failed", "success"]


async def test_steps_success_does_not_mark_failed_sleep_fresh(setup_sync):
    app, provider = setup_sync
    app.state.now = lambda: OLDER
    await sync.sync_user(app, "owner")
    app.state.now = lambda: NOW
    provider.steps = [step(value=3333)]
    provider.errors["sleep"] = ProviderError("PROVIDER_UNAVAILABLE", "second page failed")
    result = await sync.sync_user(app, "owner")
    assert result["streams"]["steps"]["last_success"] == NOW.isoformat()
    assert result["streams"]["sleep"]["last_success"] == OLDER.isoformat()
    assert stored_steps(app)["2026-10-31"]["value"] == 3333
    with app.state.db() as db:
        assert db.scalar(select(SleepSession)).payload["minutes_asleep"] == 420


async def test_invalid_late_record_rolls_back_entire_publication(setup_sync):
    app, provider = setup_sync
    await sync.sync_user(app, "owner")
    previous = stored_steps(app)
    provider.steps = [step(value=1), step("2026-09-01", 99)]
    result = await sync.sync_user(app, "owner")
    assert result["streams"]["steps"]["error"] == "INVALID_PROVIDER_DATA"
    assert stored_steps(app) == previous


@pytest.mark.parametrize("mutation", ["disconnect", "delete", "reconnect"])
async def test_inflight_sync_cannot_write_after_connection_generation_changes(setup_sync, mutation):
    app, provider = setup_sync
    await sync.sync_user(app, "owner")
    previous = stored_steps(app)
    provider.steps = [step(value=1)]
    provider.block = "steps"
    task = asyncio.create_task(sync.sync_user(app, "owner"))
    await asyncio.wait_for(provider.started.wait(), 1)
    with app.state.db() as db:
        if mutation == "delete":
            db.delete(db.get(User, "owner"))
        else:
            connection = db.get(Connection, "owner")
            connection.generation += 1
            if mutation == "disconnect":
                connection.status = "disconnected"
                connection.encrypted_token = None
        db.commit()
    provider.release.set()
    result = await asyncio.wait_for(task, 1)
    assert result["interrupted"] is True
    assert stored_steps(app) == ({} if mutation == "delete" else previous)
    with app.state.db() as db:
        if mutation == "delete":
            assert db.get(User, "owner") is None and db.get(Connection, "owner") is None
            assert not list(db.scalars(select(SyncAttempt)))
    assert provider.closed


async def test_overlapping_sync_returns_busy_without_second_provider_fetch(setup_sync):
    app, provider = setup_sync
    provider.block = "steps"
    task = asyncio.create_task(sync.sync_user(app, "owner"))
    await asyncio.wait_for(provider.started.wait(), 1)
    try:
        with pytest.raises(HTTPException) as error:
            await sync.sync_user(app, "owner")
        assert error.value.status_code == 409
        assert error.value.detail["code"] == "SYNC_BUSY"
    finally:
        provider.release.set()
        await asyncio.wait_for(task, 1)


async def test_refresh_callback_updates_encrypted_credentials_and_returns_token(
    setup_sync, monkeypatch
):
    app, _ = setup_sync
    app.state.provider_factory = None
    app.state.settings.app_mode = "live"
    app.state.settings.token_encryption_key = Fernet.generate_key().decode()
    vault = TokenVault(app.state.settings.token_encryption_key)
    original = {"access_token": "fictional-old", "refresh_token": "fictional-refresh"}
    with app.state.db() as db:
        db.get(Connection, "owner").encrypted_token = vault.encrypt(original)
        db.commit()
    refreshed = {**original, "access_token": "fictional-new"}
    calls = []

    class FakeOAuth:
        def __init__(self, *args):
            pass

        async def refresh(self, token):
            calls.append(dict(token))
            return refreshed

    class RefreshingProvider(MutableProvider):
        def __init__(self, token, *, refresh):
            super().__init__()
            self.callback = refresh
            assert token == original

        async def get_daily_steps(self, connection, start, end):
            assert await self.callback() == refreshed
            return self.steps

    monkeypatch.setattr(sync, "OAuthService", FakeOAuth)
    monkeypatch.setattr(sync, "GoogleHealthProvider", RefreshingProvider)
    result = await sync.sync_user(app, "owner")
    assert result["streams"]["steps"]["status"] == "success"
    assert calls == [original]
    with app.state.db() as db:
        assert vault.decrypt(db.get(Connection, "owner").encrypted_token) == refreshed


@pytest.mark.parametrize("key_kind", ["missing", "invalid", "wrong", "no_token"])
async def test_missing_or_wrong_vault_key_fails_without_erasing_records(setup_sync, key_kind):
    app, _ = setup_sync
    await sync.sync_user(app, "owner")
    before = stored_steps(app)
    original_key = Fernet.generate_key().decode()
    token = TokenVault(original_key).encrypt({"access_token": "fictional-sensitive-token"})
    app.state.provider_factory = None
    app.state.settings.app_mode = "live"
    app.state.settings.token_encryption_key = {
        "missing": "",
        "invalid": "invalid",
        "wrong": Fernet.generate_key().decode(),
        "no_token": original_key,
    }[key_kind]
    with app.state.db() as db:
        db.get(Connection, "owner").encrypted_token = None if key_kind == "no_token" else token
        db.commit()
    with pytest.raises(HTTPException) as caught:
        await sync.sync_user(app, "owner")
    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == "RECONNECT_REQUIRED"
    assert "fictional-sensitive-token" not in str(caught.value.detail)
    assert stored_steps(app) == before
    with app.state.db() as db:
        connection = db.get(Connection, "owner")
        assert connection.status == "reconnect_required"
        assert connection.encrypted_token == (None if key_kind == "no_token" else token)
