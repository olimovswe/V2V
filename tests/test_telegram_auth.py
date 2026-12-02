import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.api.auth import TELEGRAM_STATE_COOKIE
from app.core.config import Settings, settings
from app.services import telegram_auth
from app.services.telegram_auth import create_code_challenge


def configure_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "telegram_client_id", "test-client-id")
    monkeypatch.setattr(settings, "telegram_client_secret", "test-client-secret")
    monkeypatch.setattr(settings, "telegram_bot_id", "123456789")
    monkeypatch.setattr(
        settings,
        "telegram_redirect_uri",
        "http://test/api/v1/auth/telegram/callback",
    )


def test_telegram_redirect_uri_must_be_exact_and_secure_in_production() -> None:
    with pytest.raises(ValueError, match="exact Telegram callback URL"):
        Settings(
            telegram_client_id="client",
            telegram_client_secret="secret",
            telegram_redirect_uri="https://v2v.example/other",
        )

    with pytest.raises(ValueError, match="HTTPS in production"):
        Settings(
            environment="production",
            secret_key="p" * 40,
            telegram_client_id="client",
            telegram_client_secret="secret",
            telegram_redirect_uri="http://v2v.example/api/v1/auth/telegram/callback",
        )


def test_telegram_bot_id_must_be_numeric() -> None:
    with pytest.raises(ValueError, match="TELEGRAM_BOT_ID must contain only digits"):
        Settings(telegram_bot_id="not-a-bot-id")


@pytest.mark.asyncio
async def test_telegram_provider_is_explicitly_disabled_without_credentials(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "telegram_client_id", None)
    monkeypatch.setattr(settings, "telegram_client_secret", None)
    monkeypatch.setattr(settings, "telegram_bot_id", None)
    monkeypatch.setattr(settings, "telegram_redirect_uri", None)

    providers = await client.get("/api/v1/auth/providers")
    start = await client.get("/api/v1/auth/telegram/start")

    assert providers.json() == {"telegram_enabled": False, "google_enabled": False}
    assert start.status_code == 503


@pytest.mark.asyncio
async def test_telegram_provider_is_disabled_without_bot_id(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "telegram_client_id", "test-client-id")
    monkeypatch.setattr(settings, "telegram_client_secret", "test-client-secret")
    monkeypatch.setattr(settings, "telegram_bot_id", None)
    monkeypatch.setattr(
        settings,
        "telegram_redirect_uri",
        "http://test/api/v1/auth/telegram/callback",
    )

    providers = await client.get("/api/v1/auth/providers")
    start = await client.get("/api/v1/auth/telegram/start")

    assert providers.json() == {"telegram_enabled": False, "google_enabled": False}
    assert start.status_code == 503


@pytest.mark.asyncio
async def test_telegram_start_uses_state_cookie_and_pkce(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_telegram(monkeypatch)

    response = await client.get("/api/v1/auth/telegram/start")

    assert response.status_code == 302
    params = parse_qs(urlsplit(response.headers["location"]).query)
    state_cookie = response.cookies[TELEGRAM_STATE_COOKIE]
    state_data = jwt.decode(state_cookie, settings.secret_key, algorithms=["HS256"])
    assert params["client_id"] == ["test-client-id"]
    assert params["bot_id"] == ["123456789"]
    assert params["response_type"] == ["code"]
    assert params["scope"] == ["openid profile"]
    assert params["state"] == [state_data["state"]]
    assert params["nonce"] == [state_data["nonce"]]
    assert params["code_challenge"] == [create_code_challenge(state_data["verifier"])]
    assert params["code_challenge_method"] == ["S256"]
    assert response.headers["set-cookie"].lower().find("httponly") >= 0


@pytest.mark.asyncio
async def test_telegram_callback_creates_account_and_reuses_identity(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_telegram(monkeypatch)
    profile = {"sub": "987654321", "preferred_username": "v2v_user"}

    async def exchange_code(code: str, verifier: str, nonce: str) -> dict[str, object]:
        assert code == "telegram-auth-code"
        assert verifier
        assert nonce
        return profile

    monkeypatch.setattr("app.api.auth.exchange_telegram_code", exchange_code)

    first_start = await client.get("/api/v1/auth/telegram/start")
    first_state = jwt.decode(
        first_start.cookies[TELEGRAM_STATE_COOKIE],
        settings.secret_key,
        algorithms=["HS256"],
    )["state"]
    first_callback = await client.get(
        "/api/v1/auth/telegram/callback",
        params={"code": "telegram-auth-code", "state": first_state},
    )
    first_user = await client.get("/api/v1/auth/me")

    assert first_callback.status_code == 303
    assert first_callback.headers["location"] == "/"
    assert first_user.status_code == 200
    assert first_user.json()["email"] is None
    assert first_user.json()["telegram_username"] == "v2v_user"
    assert first_user.json()["free_seconds_left"] == settings.default_free_seconds
    first_user_id = first_user.json()["id"]

    profile["preferred_username"] = "v2v_renamed"
    second_start = await client.get("/api/v1/auth/telegram/start")
    second_state = jwt.decode(
        second_start.cookies[TELEGRAM_STATE_COOKIE],
        settings.secret_key,
        algorithms=["HS256"],
    )["state"]
    await client.get(
        "/api/v1/auth/telegram/callback",
        params={"code": "telegram-auth-code", "state": second_state},
    )
    second_user = await client.get("/api/v1/auth/me")

    assert second_user.json()["id"] == first_user_id
    assert second_user.json()["telegram_username"] == "v2v_renamed"
    assert second_user.json()["free_seconds_left"] == settings.default_free_seconds


@pytest.mark.asyncio
async def test_telegram_callback_rejects_mismatched_state(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_telegram(monkeypatch)

    async def unexpected_exchange(*_args: str) -> dict[str, object]:
        raise AssertionError("Code exchange must not run for a mismatched state")

    monkeypatch.setattr("app.api.auth.exchange_telegram_code", unexpected_exchange)
    await client.get("/api/v1/auth/telegram/start")
    response = await client.get(
        "/api/v1/auth/telegram/callback",
        params={"code": "telegram-auth-code", "state": "not-the-issued-state"},
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/?auth_error=telegram_state"
    assert (await client.get("/api/v1/auth/me")).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "returned_nonce,valid_signature,should_succeed",
    [
        ("expected-nonce", True, True),
        ("wrong-nonce", True, False),
        ("expected-nonce", False, False),
    ],
)
async def test_telegram_id_token_signature_and_nonce_are_validated(
    monkeypatch: pytest.MonkeyPatch,
    returned_nonce: str,
    valid_signature: bool,
    should_succeed: bool,
) -> None:
    configure_telegram(monkeypatch)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time.time())
    signing_key = private_key if valid_signature else rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    id_token = jwt.encode(
        {
            "iss": telegram_auth.TELEGRAM_ISSUER,
            "aud": "test-client-id",
            "sub": "987654321",
            "iat": now,
            "exp": now + 300,
            "nonce": returned_nonce,
        },
        signing_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk.update({"kid": "test-key", "use": "sig", "alg": "RS256"})

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"id_token": id_token})
        return httpx.Response(200, json={"keys": [public_jwk]})

    transport = httpx.MockTransport(handler)
    original_async_client = httpx.AsyncClient

    def mocked_async_client(*args: object, **kwargs: object) -> httpx.AsyncClient:
        return original_async_client(*args, transport=transport, **kwargs)

    monkeypatch.setattr(telegram_auth.httpx, "AsyncClient", mocked_async_client)

    if should_succeed:
        claims = await telegram_auth.exchange_telegram_code(
            "auth-code",
            "pkce-verifier",
            "expected-nonce",
        )
        assert claims["sub"] == "987654321"
    else:
        with pytest.raises(telegram_auth.TelegramAuthError):
            await telegram_auth.exchange_telegram_code(
                "auth-code",
                "pkce-verifier",
                "expected-nonce",
            )
