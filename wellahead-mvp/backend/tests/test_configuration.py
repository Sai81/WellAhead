"""Configuration isolation and an actual reversible Alembic lifecycle."""

import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect, text

from app.config import Settings
from app.db import make_database
from app.main import create_app
from app.models import Base
from app.schemas import UserSettings

BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("mode", ["live", "demo", "test"])
def test_default_database_is_specific_to_process_mode(mode):
    settings = Settings(app_mode=mode, database_url="", _env_file=None)
    assert Path(settings.database_url.removeprefix("sqlite:///")).name == f"{mode}.db"
    assert settings.max_questions == 2


@pytest.mark.parametrize(
    "mode,filename",
    [
        ("demo", "live.db"),
        ("test", "live.db"),
        ("live", "demo.db"),
        ("test", "demo.db"),
        ("live", "test.db"),
        ("demo", "test.db"),
    ],
)
def test_modes_cannot_open_another_modes_database(tmp_path, mode, filename):
    with pytest.raises(ValidationError, match="Database filename must match"):
        Settings(app_mode=mode, database_url=f"sqlite:///{tmp_path / filename}", _env_file=None)


def test_mode_isolation_rejects_symlink_alias_to_live_database(tmp_path):
    live = tmp_path / "live.db"
    live.touch()
    alias = tmp_path / "demo.db"
    alias.symlink_to(live)
    with pytest.raises(ValidationError):
        Settings(app_mode="demo", database_url=f"sqlite:///{alias}", _env_file=None)


@pytest.mark.parametrize("url", ["postgresql://localhost/wellahead", "sqlite:///:memory:"])
def test_unsupported_database_urls_are_rejected(url):
    with pytest.raises(ValidationError):
        Settings(app_mode="test", database_url=url, _env_file=None)


@pytest.mark.parametrize(
    "setting",
    [
        {"sync_interval_seconds": 0},
        {"max_questions": 3},
        {"app_origin": "file:///tmp/app"},
        {"app_origin": "http:"},
        {"app_origin": "http://localhost:5173/path"},
        {"app_origin": "http://localhost:5173?query=1"},
        {"api_origin": "https://user:password@example.org"},
        {"api_origin": "http://localhost:8000#fragment"},
    ],
)
def test_configuration_requires_valid_limits_and_exact_origins(setting):
    with pytest.raises(ValidationError):
        Settings(app_mode="test", database_url="", _env_file=None, **setting)


@pytest.mark.parametrize(
    "origin,secure",
    [
        ("http://localhost:8000", False),
        ("http://127.0.0.1:8000", False),
        ("http://[::1]:8000", False),
        ("https://well.example", True),
    ],
)
def test_cookie_security_tracks_localhost_exception(origin, secure):
    assert Settings(api_origin=origin, database_url="", _env_file=None).secure_cookie is secure


def test_remote_browser_origins_remain_exact_without_loopback_expansion():
    settings = Settings(
        app_origin="https://app.example",
        api_origin="https://api.example",
        database_url="",
        _env_file=None,
    )
    assert settings.browser_origins == ["https://api.example", "https://app.example"]


@pytest.mark.parametrize(
    "value",
    [
        {"timezone": "Mars/Olympus"},
        {"duration_minutes": 15},
        {"safety": "probably_ok"},
        {"unknown_setting": True},
        {"availability": [{"date": "2026-11-02", "start": "12:30", "end": "12:00"}]},
        {"availability": [{"date": "2026-11-02", "start": "12:00+02:00", "end": "12:30+02:00"}]},
        {"availability": [{"date": "2026-11-02", "start": "12:00", "end": "12:30"}] * 2},
    ],
)
def test_settings_reject_unknown_fields_invalid_zones_and_conflicting_slots(value):
    with pytest.raises(ValidationError):
        UserSettings.model_validate(value)


@pytest.mark.parametrize("preexisting", [False, True])
def test_database_file_is_owner_only_and_foreign_keys_are_enabled(tmp_path, preexisting):
    path = tmp_path / "private" / "test.db"
    if preexisting:
        path.parent.mkdir()
        path.touch(mode=0o644)
        path.chmod(0o644)
    engine, _ = make_database(f"sqlite:///{path}")
    try:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        with engine.connect() as connection:
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
            assert connection.scalar(text("PRAGMA secure_delete")) == 1
            assert connection.scalar(text("PRAGMA journal_mode")) == "delete"
    finally:
        engine.dispose()


def test_actual_migrations_upgrade_downgrade_upgrade_and_boot_app(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setenv("APP_MODE", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    expected_tables = set(Base.metadata.tables)

    command.upgrade(config, "head")
    engine, _ = make_database(f"sqlite:///{path}")
    try:
        assert set(inspect(engine).get_table_names()) == expected_tables | {"alembic_version"}
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
        # Schema inspection verifies migrations, not create_all, carry ownership constraints.
        keys = inspect(engine).get_foreign_keys("daily_records")
        assert any(
            key["referred_table"] == "users" and key["options"].get("ondelete") == "CASCADE"
            for key in keys
        )
    finally:
        engine.dispose()

    command.downgrade(config, "base")
    engine, _ = make_database(f"sqlite:///{path}")
    try:
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    finally:
        engine.dispose()
    command.upgrade(config, "head")

    # App startup uses the migrated schema without metadata.create_all.
    app = create_app(Settings(_env_file=None), now=lambda: datetime(2026, 11, 1, tzinfo=UTC))
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok", "mode": "test"}
        assert client.get("/api/v1/session").json()["authenticated"] is False
        assert (
            client.post(
                "/api/v1/demo/session", json={"profile": "usual", "adult_confirmed": True}
            ).status_code
            == 404
        )
        assert client.post("/api/v1/demo/past-plan").status_code == 404


def test_live_process_never_exposes_fixture_session_routes_after_migration(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'live.db'}")
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(config, "head")
    app = create_app(Settings(_env_file=None))
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/v1/demo/session", json={"profile": "usual", "adult_confirmed": True}
            ).status_code
            == 404
        )
        assert client.post("/api/v1/demo/past-plan").status_code == 404
