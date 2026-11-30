"""OAuth helpers. The API must bind and consume pending state server-side."""

import hmac
import json
import secrets
import time

import httpx
from authlib.oauth2.client import OAuth2Client
from authlib.oidc.core import CodeIDToken
from cryptography.fernet import Fernet, InvalidToken
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from .provider import SCOPES, ProviderError

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"


class TokenVault:
    def __init__(self, key: str):
        if not key:
            raise ValueError(
                "TOKEN_ENCRYPTION_KEY is required; never regenerate it for an existing database."
            )
        self.fernet = Fernet(key.encode())

    def encrypt(self, token: dict) -> str:
        return self.fernet.encrypt(json.dumps(token, separators=(",", ":")).encode()).decode()

    def decrypt(self, value: str) -> dict:
        try:
            return json.loads(self.fernet.decrypt(value.encode()))
        except (InvalidToken, ValueError):
            raise ProviderError(
                "RECONNECT_REQUIRED",
                "Stored credentials cannot be decrypted with the configured key.",
            ) from None


class OAuthService:
    def __init__(
        self, client_id: str, client_secret: str, redirect_uri: str, *, client=None, now=time.time
    ):
        self.client_id, self.client_secret, self.redirect_uri = (
            client_id,
            client_secret,
            redirect_uri,
        )
        self.client = client
        self.now = now

    def authorization_url(self) -> tuple[str, dict]:
        if not self.client_id or not self.client_secret:
            raise ProviderError(
                "PROVIDER_UNAVAILABLE", "Configure the local Google OAuth client first."
            )
        pending = {
            "state": secrets.token_urlsafe(32),
            "nonce": secrets.token_urlsafe(32),
            "code_verifier": secrets.token_urlsafe(64),
            "expires_at": self.now() + 600,
        }
        oauth = OAuth2Client(
            session=None,
            client_id=self.client_id,
            redirect_uri=self.redirect_uri,
            scope=" ".join(SCOPES),
            code_challenge_method="S256",
        )
        url, _ = oauth.create_authorization_url(
            AUTHORIZE_URL,
            state=pending["state"],
            nonce=pending["nonce"],
            code_verifier=pending["code_verifier"],
            access_type="offline",
            prompt="consent",
            include_granted_scopes="true",
        )
        return url, pending

    async def _request(self, method, url, **kwargs):
        try:
            if self.client is None:
                async with httpx.AsyncClient(timeout=15) as client:
                    response = await client.request(method, url, **kwargs)
            else:
                response = await self.client.request(method, url, timeout=15, **kwargs)
        except httpx.TransportError:
            raise ProviderError(
                "PROVIDER_UNAVAILABLE", "Google authorization is temporarily unavailable."
            ) from None
        try:
            payload = response.json()
        except ValueError:
            raise ProviderError(
                "INVALID_PROVIDER_DATA", "Invalid authorization response."
            ) from None
        if not isinstance(payload, dict):
            raise ProviderError("INVALID_PROVIDER_DATA", "Invalid authorization response.")
        if response.is_error:
            if payload.get("error") == "invalid_grant":
                raise ProviderError(
                    "RECONNECT_REQUIRED", "Google authorization expired or was revoked. Reconnect."
                )
            raise ProviderError(
                "PROVIDER_UNAVAILABLE", "Google authorization rejected the request."
            )
        return payload

    async def exchange(
        self, code: str, state: str, pending: dict, expected_subject: str | None = None
    ) -> dict:
        # Root consumes pending state before invoking this method, including failures.
        if (
            not pending
            or pending.get("expires_at", 0) < self.now()
            or not state
            or not hmac.compare_digest(state, pending.get("state", ""))
        ):
            raise ProviderError(
                "INVALID_TRANSITION", "Authorization state expired or did not match. Start again."
            )
        token = await self._request(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
                "code_verifier": pending["code_verifier"],
            },
        )
        if not token.get("access_token") or not token.get("id_token"):
            raise ProviderError(
                "INVALID_PROVIDER_DATA", "Google authorization did not return required credentials."
            )
        keys = await self._request("GET", JWKS_URL)
        try:
            verified = jwt.decode(
                token["id_token"], KeySet.import_key_set(keys), algorithms=["RS256"]
            )
            claims = CodeIDToken(
                verified.claims,
                verified.header,
                options={
                    "iss": {
                        "essential": True,
                        "values": ["https://accounts.google.com", "accounts.google.com"],
                    },
                    "aud": {"essential": True, "value": self.client_id},
                    "exp": {"essential": True},
                    "iat": {"essential": True},
                },
                params={
                    "nonce": pending["nonce"],
                    "client_id": self.client_id,
                    "access_token": token["access_token"],
                },
            )
            claims.validate(now=self.now(), leeway=30)
            subject = claims["sub"]
            if (
                not isinstance(subject, str)
                or not subject
                or (expected_subject and not hmac.compare_digest(expected_subject, subject))
            ):
                raise ValueError
        except (JoseError, ValueError, KeyError, TypeError):
            raise ProviderError(
                "NOT_AUTHENTICATED",
                "Google identity validation failed. Reconnect with the original account.",
            ) from None
        token["expires_at"] = self.now() + int(token.get("expires_in", 3600))
        token.pop("id_token", None)
        return {"token": token, "subject": subject}

    async def refresh(self, token: dict) -> dict:
        if not token.get("refresh_token"):
            raise ProviderError("RECONNECT_REQUIRED", "Reconnect to grant offline access.")
        refreshed = await self._request(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": token["refresh_token"],
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
        )
        if not refreshed.get("access_token"):
            raise ProviderError("RECONNECT_REQUIRED", "Google did not refresh access. Reconnect.")
        merged = {
            **token,
            **refreshed,
            "expires_at": self.now() + int(refreshed.get("expires_in", 3600)),
        }
        merged.pop("id_token", None)
        return merged

    async def revoke(self, token: dict) -> bool:
        try:
            # Revocation can have an empty successful body.
            data = {"token": token.get("refresh_token") or token.get("access_token", "")}
            if self.client is not None:
                response = await self.client.post(REVOKE_URL, data=data, timeout=10)
            else:
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.post(REVOKE_URL, data=data)
            return response.is_success
        except httpx.HTTPError:
            return False
