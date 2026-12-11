import json
import secrets
from contextlib import contextmanager

import httpx
from flask import current_app, session

from .db import transaction
from .oauth import OAuthService, TokenVault
from .provider import (
    ACTIVITY_SCOPE,
    CALENDAR_SCOPE,
    HEALTH_SCOPES,
    HEART_RATE_SCOPE,
    SLEEP_SCOPE,
    GoogleClient,
    ProviderError,
    scopes_of,
)


def database():
    return current_app.config["DATABASE"]


def clock():
    return current_app.config["CLOCK"]()


def oauth_ready() -> bool:
    config = current_app.config
    return all(config[key] for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "TOKEN_KEY"))


@contextmanager
def authorization():
    if not oauth_ready():
        raise ProviderError("GOOGLE_NOT_CONFIGURED", "Configure the Google OAuth client first.")
    config = current_app.config
    with httpx.Client(timeout=8, transport=config.get("GOOGLE_TRANSPORT")) as client:
        yield OAuthService(
            config["GOOGLE_CLIENT_ID"],
            config["GOOGLE_CLIENT_SECRET"],
            config["GOOGLE_REDIRECT_URI"],
            client=client,
            now=lambda: clock().timestamp(),
        )


def vault() -> TokenVault:
    if not oauth_ready():
        raise ProviderError("GOOGLE_NOT_CONFIGURED")
    return TokenVault(current_app.config["TOKEN_KEY"])


def begin(user_id: str | None) -> str:
    with authorization() as oauth:
        url, pending = oauth.authorization_url()
    identifier = secrets.token_urlsafe(32)
    previous = session.pop("google_pending", None)
    with transaction(database(), write=True) as db:
        db.execute(
            "DELETE FROM pending_google_consent WHERE id = ? OR expires_at < ?",
            (previous, clock().timestamp()),
        )
        user = db.execute("SELECT google_subject FROM users WHERE id = ?", (user_id,)).fetchone()
        db.execute(
            "INSERT INTO pending_google_consent VALUES (?, ?, ?, ?)",
            (
                identifier,
                json.dumps(pending),
                user["google_subject"] if user else None,
                pending["expires_at"],
            ),
        )
    session["google_pending"] = identifier
    return url


def complete(code: str, state: str, *, denied: bool) -> None:
    with transaction(database(), write=True) as db:
        pending = db.execute(
            "DELETE FROM pending_google_consent WHERE id = ? RETURNING *",
            (session.pop("google_pending", None),),
        ).fetchone()
    if not pending or denied or not code:
        raise ProviderError("CONSENT_INCOMPLETE", "Google connection was not completed.")
    with authorization() as oauth:
        result = oauth.exchange(
            code, state, json.loads(pending["pending"]), pending["expected_subject"]
        )
    with transaction(database(), write=True) as db:
        db.execute(
            "INSERT INTO users VALUES (?, ?) ON CONFLICT(google_subject) DO NOTHING",
            (secrets.token_hex(16), result["subject"]),
        )
        user_id = db.execute(
            "SELECT id FROM users WHERE google_subject = ?", (result["subject"],)
        ).fetchone()["id"]
        token = {**result["token"]}
        previous = db.execute(
            "SELECT encrypted_token FROM google_connections WHERE user_id = ?", (user_id,)
        ).fetchone()
        if previous and not token.get("refresh_token"):
            try:
                refresh_token = vault().decrypt(previous["encrypted_token"]).get("refresh_token")
            except ProviderError:
                refresh_token = None
            if refresh_token:
                token["refresh_token"] = refresh_token
        db.execute(
            "INSERT INTO google_connections VALUES (?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET "
            "generation = excluded.generation, encrypted_token = excluded.encrypted_token",
            (user_id, secrets.token_hex(16), vault().encrypt(token)),
        )
    session.clear()
    session["user_id"] = user_id
    session.rotate = True


def connection(user_id: str) -> dict:
    with transaction(database()) as db:
        row = db.execute(
            "SELECT * FROM google_connections WHERE user_id = ?", (user_id,)
        ).fetchone()
    if not row:
        raise ProviderError("RECONNECT_REQUIRED", "Connect your Google account.")
    return dict(row)


def capabilities(user_id: str | None) -> tuple[dict[str, bool], bool]:
    empty = {"steps": False, "sleep": False, "heart_rate": False, "calendar": False}
    if not user_id:
        return empty, False
    try:
        token = vault().decrypt(connection(user_id)["encrypted_token"])
    except ProviderError:
        return empty, False
    scopes = scopes_of(token)
    return {
        "steps": ACTIVITY_SCOPE in scopes,
        "sleep": SLEEP_SCOPE in scopes,
        "heart_rate": HEART_RATE_SCOPE in scopes,
        "calendar": CALENDAR_SCOPE in scopes,
    }, bool(token.get("refresh_token"))


@contextmanager
def google_client(user_id: str, *, health_only: bool = False):
    link = connection(user_id)
    grant = vault().decrypt(link["encrypted_token"])
    granted_scopes = scopes_of(grant)
    health_scopes = granted_scopes & HEALTH_SCOPES
    # Google Health rejects Calendar scopes even when all required Health scopes are present.
    scoped = health_only and bool(health_scopes and granted_scopes - health_scopes - {"openid"})

    def select_access(stored):
        return stored.get("health_access", {}) if scoped else stored

    def expires_soon(access):
        return access.get("expires_at", 0) <= clock().timestamp() + 30

    token = select_access(grant)

    def newer_access(access):
        return not expires_soon(access) and any(
            access.get(key) != token.get(key) for key in ("access_token", "expires_at")
        )

    with authorization() as oauth:

        def refresh():
            nonlocal token
            current = connection(user_id)
            if current["generation"] != link["generation"]:
                raise ProviderError("RECONNECT_REQUIRED")
            latest = vault().decrypt(current["encrypted_token"])
            access = select_access(latest)
            if newer_access(access):
                token = access
                return token
            if scoped:
                health_access = oauth.refresh(latest, scopes=health_scopes)
                latest["refresh_token"] = health_access.pop(
                    "refresh_token", latest["refresh_token"]
                )
                latest["health_access"] = health_access
            else:
                latest = oauth.refresh(latest)
            encrypted = vault().encrypt(latest)
            with transaction(database(), write=True) as db:
                wrote = db.execute(
                    "UPDATE google_connections SET encrypted_token = ? "
                    "WHERE user_id = ? AND generation = ? AND encrypted_token = ?",
                    (encrypted, user_id, link["generation"], current["encrypted_token"]),
                ).rowcount
            if not wrote:
                # A concurrent refresh may have updated the other access token.
                current = connection(user_id)
                if current["generation"] != link["generation"]:
                    raise ProviderError("RECONNECT_REQUIRED")
                concurrent = select_access(vault().decrypt(current["encrypted_token"]))
                if newer_access(concurrent):
                    token = concurrent
                    return token
            token = select_access(latest)
            return token

        if expires_soon(token):
            refresh()
        yield GoogleClient(oauth.client, token, refresh), link["generation"]
