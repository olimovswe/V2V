import base64
import hashlib
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import settings

TELEGRAM_ISSUER = "https://oauth.telegram.org"
TELEGRAM_AUTHORIZE_URL = f"{TELEGRAM_ISSUER}/auth"
TELEGRAM_TOKEN_URL = f"{TELEGRAM_ISSUER}/token"
TELEGRAM_JWKS_URL = f"{TELEGRAM_ISSUER}/.well-known/jwks.json"


class TelegramAuthError(Exception):
    pass


def create_code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def build_telegram_authorization_url(state: str, nonce: str, verifier: str) -> str:
    if (
        not settings.telegram_client_id
        or not settings.telegram_bot_id
        or not settings.telegram_redirect_uri
    ):
        raise TelegramAuthError("Telegram login sozlanmagan")
    query = urlencode(
        {
            "client_id": settings.telegram_client_id,
            "bot_id": settings.telegram_bot_id,
            "redirect_uri": settings.telegram_redirect_uri,
            "response_type": "code",
            "scope": "openid profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": create_code_challenge(verifier),
            "code_challenge_method": "S256",
        }
    )
    return f"{TELEGRAM_AUTHORIZE_URL}?{query}"


async def exchange_telegram_code(code: str, verifier: str, nonce: str) -> dict[str, object]:
    client_id = settings.telegram_client_id
    client_secret = settings.telegram_client_secret
    redirect_uri = settings.telegram_redirect_uri
    if not client_id or not client_secret or not redirect_uri:
        raise TelegramAuthError("Telegram login sozlanmagan")

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            token_response = await client.post(
                TELEGRAM_TOKEN_URL,
                auth=(client_id, client_secret),
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "code_verifier": verifier,
                },
            )
            token_response.raise_for_status()
            token_data = token_response.json()
            if not isinstance(token_data, dict):
                raise TelegramAuthError("Telegram token javobi noto'g'ri")
            id_token = token_data.get("id_token")
            if not isinstance(id_token, str):
                raise TelegramAuthError("Telegram ID token kelmadi")

            jwks_response = await client.get(TELEGRAM_JWKS_URL)
            jwks_response.raise_for_status()
            jwks_data = jwks_response.json()
            if not isinstance(jwks_data, dict) or not isinstance(jwks_data.get("keys"), list):
                raise TelegramAuthError("Telegram public key javobi noto'g'ri")
            jwks = jwks_data["keys"]
    except httpx.RequestError as exc:
        raise TelegramAuthError("Telegram xizmatiga ulanib bo'lmadi") from exc
    except httpx.HTTPStatusError as exc:
        raise TelegramAuthError("Telegram login so'rovini rad etdi") from exc
    except ValueError as exc:
        raise TelegramAuthError("Telegram javobi noto'g'ri") from exc

    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") != "RS256":
            raise TelegramAuthError("Telegram ID token algoritmi qo'llanmaydi")
        key_data = next(
            key for key in jwks
            if isinstance(key, dict) and key.get("kid") == header.get("kid")
        )
        signing_key = jwt.PyJWK.from_dict(key_data).key
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=TELEGRAM_ISSUER,
            options={"require": ["exp", "iat", "sub", "nonce"]},
        )
    except (jwt.PyJWTError, StopIteration, TypeError, ValueError) as exc:
        raise TelegramAuthError("Telegram ID token tasdiqlanmadi") from exc

    if claims.get("nonce") != nonce:
        raise TelegramAuthError("Telegram ID token nonce mos kelmadi")
    audiences = claims.get("aud")
    if isinstance(audiences, list) and len(audiences) > 1 and claims.get("azp") != client_id:
        raise TelegramAuthError("Telegram ID token authorized party mos kelmadi")
    if not isinstance(claims.get("sub"), str) or not claims["sub"].isdigit():
        raise TelegramAuthError("Telegram foydalanuvchi identifikatori noto'g'ri")
    return claims
