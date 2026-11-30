from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.fernet import Fernet

from app import create_app
from app.db import transaction
from app.oauth import TokenVault


@pytest.fixture
def clock():
    time = [datetime(2026, 11, 30, 12, tzinfo=UTC)]
    return time


@pytest.fixture
def demo(tmp_path, clock):
    return create_app(
        {"MODE": "test", "DATA_DIR": tmp_path, "CLOCK": lambda: clock[0], "TESTING": True}
    ).test_client()


@pytest.fixture
def live_factory(tmp_path, clock):
    def factory(handler):
        return create_app(
            {
                "MODE": "live",
                "DATA_DIR": tmp_path,
                "CLOCK": lambda: clock[0],
                "TESTING": True,
                "SECRET_KEY": "fictional-test-key",
                "GOOGLE_CLIENT_ID": "fictional-client",
                "GOOGLE_CLIENT_SECRET": "fictional-secret",
                "GOOGLE_TRANSPORT": httpx.MockTransport(handler),
                "TOKEN_KEY": Fernet.generate_key().decode(),
            }
        )

    return factory


def connect_fixture(app, browser, scopes, *, expired=False):
    """Set up an authorized test account when the OAuth flow is outside the test."""
    now = app.config["CLOCK"]()
    token = {
        "access_token": "fixture-access",
        "refresh_token": "fixture-refresh",
        "scope": " ".join(scopes),
        "expires_at": (now + timedelta(seconds=-1 if expired else 3600)).timestamp(),
    }
    encrypted = TokenVault(app.config["TOKEN_KEY"]).encrypt(token)
    with transaction(app.config["DATABASE"], write=True) as db:
        db.execute("INSERT INTO users VALUES ('u1', 'subject-1')")
        db.execute("INSERT INTO google_connections VALUES ('u1', 'first-grant', ?)", (encrypted,))
    with browser.session_transaction() as session:
        session["user_id"] = "u1"


def csrf_headers(browser):
    return {"X-CSRF-Token": browser.get("/api/v1/session").json["csrf_token"]}
