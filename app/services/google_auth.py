import asyncio
import base64
import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import settings

GOOGLE_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_ENDPOINT = "https://www.googleapis.com/oauth2/v3/certs"
_jwks: dict[str, Any] = {"keys": []}
_jwks_expires_at = 0.0
_jwks_lock = asyncio.Lock()


class GoogleAuthError(Exception):
    pass


def _base64url_sha256(value: str) -> str:
    digest = hashlib.sha256(value.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_google_authorization_url(state: str, nonce: str, verifier: str) -> str:
    parameters = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "response_mode": "form_post",
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "code_challenge": _base64url_sha256(verifier),
        "code_challenge_method": "S256",
    }
    return f"{GOOGLE_AUTHORIZATION_ENDPOINT}?{urlencode(parameters)}"


async def _get_google_jwks(force_refresh: bool = False) -> dict[str, Any]:
    global _jwks, _jwks_expires_at
    if not force_refresh and time.monotonic() < _jwks_expires_at:
        return _jwks
    async with _jwks_lock:
        if not force_refresh and time.monotonic() < _jwks_expires_at:
            return _jwks
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                response = await client.get(GOOGLE_JWKS_ENDPOINT)
                response.raise_for_status()
                keys = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GoogleAuthError("Google signing keys could not be loaded") from exc
        if not isinstance(keys, dict) or not isinstance(keys.get("keys"), list):
            raise GoogleAuthError("Google signing keys response is invalid")
        _jwks = keys
        _jwks_expires_at = time.monotonic() + 3600
        return _jwks


async def _signing_key(kid: str) -> rsa.RSAPublicKey:
    key_set = await _get_google_jwks()
    key = next((item for item in key_set["keys"] if item.get("kid") == kid), None)
    if key is None:
        key_set = await _get_google_jwks(force_refresh=True)
        key = next((item for item in key_set["keys"] if item.get("kid") == kid), None)
    if key is None:
        raise GoogleAuthError("Google signing key was not found")
    try:
        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(key))
    except (TypeError, ValueError, jwt.PyJWTError) as exc:
        raise GoogleAuthError("Google signing key is invalid") from exc
    if not isinstance(public_key, rsa.RSAPublicKey):
        raise GoogleAuthError("Google signing key has an unsupported type")
    return public_key


async def exchange_google_code(code: str, verifier: str, nonce: str) -> dict[str, Any]:
    form = {
        "code": code,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "redirect_uri": settings.google_redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(GOOGLE_TOKEN_ENDPOINT, data=form)
            response.raise_for_status()
            tokens = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise GoogleAuthError("Google authorization code exchange failed") from exc

    encoded_token = tokens.get("id_token") if isinstance(tokens, dict) else None
    if not isinstance(encoded_token, str):
        raise GoogleAuthError("Google did not return an ID token")
    try:
        header = jwt.get_unverified_header(encoded_token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise GoogleAuthError("Google ID token algorithm is unsupported")
        public_key = await _signing_key(header["kid"])
        claims = jwt.decode(
            encoded_token,
            public_key,
            algorithms=["RS256"],
            audience=settings.google_client_id,
            issuer=["https://accounts.google.com", "accounts.google.com"],
            leeway=60,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce", "email", "email_verified"]},
        )
    except GoogleAuthError:
        raise
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise GoogleAuthError("Google ID token validation failed") from exc
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise GoogleAuthError("Google subject is missing")
    if not isinstance(claims.get("email"), str) or not claims["email"].strip():
        raise GoogleAuthError("Google email is missing")
    if claims.get("email_verified") is not True:
        raise GoogleAuthError("Google email is not verified")
    if not isinstance(claims.get("nonce"), str) or not hmac.compare_digest(claims["nonce"], nonce):
        raise GoogleAuthError("Google nonce does not match")
    return claims
