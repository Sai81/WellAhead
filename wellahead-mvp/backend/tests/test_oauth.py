import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc import jwt
from joserfc.jwk import RSAKey

from app.oauth import JWKS_URL, TOKEN_URL, OAuthService, TokenVault
from app.provider import ProviderError


def test_authorization_uses_state_nonce_offline_and_s256():
    url, pending = OAuthService("client", "secret", "http://localhost/callback").authorization_url()
    query = parse_qs(urlparse(url).query)
    assert query["client_id"] == ["client"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["state"] == [pending["state"]]
    assert query["nonce"] == [pending["nonce"]]
    assert query["access_type"] == ["offline"]
    assert pending["code_verifier"] not in url


def test_vault_roundtrip_and_wrong_key_rejected():
    vault = TokenVault(Fernet.generate_key().decode())
    encrypted = vault.encrypt({"refresh_token": "fictional-secret"})
    assert "fictional-secret" not in encrypted
    assert vault.decrypt(encrypted) == {"refresh_token": "fictional-secret"}
    with pytest.raises(ProviderError):
        TokenVault(Fernet.generate_key().decode()).decrypt(encrypted)
    with pytest.raises(ValueError):
        TokenVault("")


@pytest.mark.parametrize("problem", ["state", "expired"])
async def test_state_failures_do_not_exchange_tokens(problem):
    service = OAuthService("client", "secret", "http://localhost/callback")
    _, pending = service.authorization_url()
    if problem == "expired":
        pending["expires_at"] = 0
    with pytest.raises(ProviderError) as error:
        await service.exchange(
            "unused", "wrong" if problem == "state" else pending["state"], pending
        )
    assert error.value.code == "INVALID_TRANSITION"


@pytest.mark.parametrize("problem", [None, "nonce", "subject", "audience", "expired"])
async def test_identity_signature_nonce_audience_expiry_subject(problem):
    now = time.time()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    jwk = RSAKey.import_key(public, {"kid": "fictional"}).as_dict()
    service = OAuthService("client", "secret", "http://localhost/callback", now=lambda: now)
    _, pending = service.authorization_url()
    claims = {
        "iss": "https://accounts.google.com",
        "sub": "original",
        "aud": "other" if problem == "audience" else "client",
        "iat": int(now),
        "exp": int(now - 60) if problem == "expired" else int(now + 3600),
        "nonce": "wrong" if problem == "nonce" else pending["nonce"],
    }
    encoded = jwt.encode({"alg": "RS256", "kid": "fictional"}, claims, RSAKey.import_key(private))

    async def handle(request):
        if str(request.url) == TOKEN_URL:
            return httpx.Response(
                200, json={"access_token": "fictional", "id_token": encoded, "expires_in": 3600}
            )
        assert str(request.url) == JWKS_URL
        return httpx.Response(200, json={"keys": [jwk]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        service.client = client
        if problem:
            with pytest.raises(ProviderError) as error:
                await service.exchange(
                    "code",
                    pending["state"],
                    pending,
                    expected_subject="different" if problem == "subject" else "original",
                )
            assert error.value.code == "NOT_AUTHENTICATED"
        else:
            result = await service.exchange(
                "code", pending["state"], pending, expected_subject="original"
            )
            assert result["subject"] == "original" and "id_token" not in result["token"]


async def test_invalid_refresh_grant_requires_reconnection():
    async def handle(request):
        return httpx.Response(
            400, json={"error": "invalid_grant", "error_description": "private details"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ProviderError) as error:
            await OAuthService(
                "client", "secret", "http://localhost/callback", client=client
            ).refresh({"refresh_token": "fictional"})
    assert error.value.code == "RECONNECT_REQUIRED"
    assert "private" not in str(error.value)
